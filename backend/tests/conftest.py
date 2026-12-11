import os
import tempfile

import pytest

_tmp = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp}/test.db"
os.environ["DATA_DIR"] = _tmp
os.environ["ANTHROPIC_API_KEY"] = ""
os.environ["LLM_PROVIDER"] = "ollama"
os.environ["LLM_MODEL"] = ""  # tests never use your real model settings
os.environ["ANTHROPIC_API_KEY"] = ""
os.environ["GOOGLE_MAPS_API_KEY"] = ""
os.environ["SEARCH_PROVIDER"] = "none"
os.environ["OLLAMA_URL"] = "http://127.0.0.1:9"  # nothing listens: tests never hit a real model
os.environ["IH_NO_NOTIFY"] = "1"  # no Windows pop-ups while testing

from fastapi.testclient import TestClient  # noqa: E402

from app.db import SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Base  # noqa: E402
from app.services import policy  # noqa: E402


@pytest.fixture()
def db():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as s:
        yield s


@pytest.fixture()
def client(db):
    with TestClient(app) as c:
        yield c


@pytest.fixture()
def fake_sender():
    sent = []
    real = policy.EXECUTORS.get("EMAIL_SEND_OUTREACH")
    policy.EXECUTORS["EMAIL_SEND_OUTREACH"] = lambda db, payload: sent.append(payload) or {"id": len(sent)}
    yield sent
    policy.EXECUTORS["EMAIL_SEND_OUTREACH"] = real  # restore the real Gmail executor for later tests
