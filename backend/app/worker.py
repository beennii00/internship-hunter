"""Scheduler process: `uv run python -m app.worker`. Runs the daily pipelines from Settings -> Schedules.

- State lives in the database, so restarts lose nothing; schedules are re-read every 10 minutes.
- One worker at a time (a local port is held as a lock); a module never overlaps itself (runner locks +
  max_instances=1); missed runs within 1 hour still run (misfire grace); failed modules retry twice.
- Every 5 min: send what was approved (and ★ emails whose 60-minute window ended). Every 30 min: check Gmail."""
import logging
import socket
import sys
import time
from datetime import datetime, timedelta

from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger

from . import pipeline  # noqa: F401  registers modules/pipelines
from .db import SessionLocal
from .discovery import runner
from .models import DiscoveryRun
from .services import policy, settings_store

log = logging.getLogger("worker")
LOCK_PORT = 47811
TZ = "Europe/Madrid"


def run_pipeline(name: str) -> None:
    for module in runner.PIPELINES[name]:
        for attempt in range(3):
            rid = runner.run(module, SessionLocal)
            if rid is None:
                break  # disabled source or already running
            with SessionLocal() as db:
                status = db.get(DiscoveryRun, rid).status
            if status != "FAILED":
                break
            log.warning("%s failed (attempt %d), retrying", module, attempt + 1)
            time.sleep(60 * (attempt + 1))


def _sync_schedules(sched: BlockingScheduler) -> None:
    with SessionLocal() as db:
        wanted = settings_store.get(db, "schedules")
    for name, hhmm in wanted.items():
        if name not in runner.PIPELINES:
            continue
        h, m = (int(x) for x in hhmm.split(":"))
        trig = CronTrigger(hour=h, minute=m, timezone=TZ)
        if sched.get_job(name):
            sched.reschedule_job(name, trigger=trig)
        else:
            sched.add_job(run_pipeline, trig, args=[name], id=name, max_instances=1, coalesce=True, misfire_grace_time=3600)


def missed_today(now=None) -> list[str]:
    """Daily pipelines whose time already passed today but that didn't run today (PC was off / app closed)."""
    from datetime import datetime
    from zoneinfo import ZoneInfo
    now = now or datetime.now(ZoneInfo(TZ))
    start_of_day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    with SessionLocal() as db:
        wanted = settings_store.get(db, "schedules")
        out = []
        for name, hhmm in sorted(wanted.items(), key=lambda kv: kv[1]):
            if name not in runner.PIPELINES:
                continue
            h, m = (int(x) for x in hhmm.split(":"))
            if now < now.replace(hour=h, minute=m, second=0, microsecond=0):
                continue  # not due yet today: the normal schedule will run it
            first = runner.PIPELINES[name][0]
            ran = db.query(DiscoveryRun).filter(DiscoveryRun.module == first,
                                                DiscoveryRun.started_at >= start_of_day.astimezone(ZoneInfo("UTC"))).count()
            if not ran:
                out.append(name)
        return out


def catch_up() -> None:
    names = missed_today()
    if names:
        with SessionLocal() as db:
            policy.log(db, "worker", "catch_up", "haciendo las tareas de hoy que faltaban: " + ", ".join(names))
            db.commit()
    for name in names:
        run_pipeline(name)


def main() -> None:
    lock = socket.socket()
    try:
        lock.bind(("127.0.0.1", LOCK_PORT))
    except OSError:
        sys.exit("Another worker is already running.")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    sched = BlockingScheduler(timezone=TZ)
    _sync_schedules(sched)
    sched.add_job(_sync_schedules, "interval", minutes=10, args=[sched], id="sync")
    sched.add_job(lambda: runner.run("approved_backlog", SessionLocal), "interval", minutes=5, id="backlog", max_instances=1)
    sched.add_job(lambda: runner.run("gmail_monitor", SessionLocal), "interval", minutes=30, id="gmail", max_instances=1,
                  coalesce=True, misfire_grace_time=None,  # after the PC sleeps: read right away, once
                  next_run_time=datetime.now() + timedelta(minutes=3))  # replies, bounces and "do not contact"
    sched.add_job(lambda: runner.run("daily_report", SessionLocal), CronTrigger(hour=21, minute=0, timezone=TZ), id="report")
    # PC was off or asleep at a scheduled time: check every 30 min (first check 2 min after start) and run what was missed
    sched.add_job(catch_up, "interval", minutes=30, next_run_time=datetime.now() + timedelta(minutes=2), id="catch_up",
                  max_instances=1, coalesce=True)
    with SessionLocal() as db:
        policy.log(db, "worker", "start", "programador en marcha: " + ", ".join(sorted(j.id for j in sched.get_jobs())))
        db.commit()
    log.info("worker running; jobs: %s", [(j.id, str(j.trigger)) for j in sched.get_jobs()])
    sched.start()


if __name__ == "__main__":
    main()
