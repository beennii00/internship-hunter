"use client";
import Link from "next/link";
import { ReconnectGmail } from "@/components/GmailConnect";
import { ErrorLine, Page, Panel, STAGES, Table, Tag, fmt } from "@/components/ui";
import { useApi } from "@/lib/useApi";

type Home = {
  stages: Record<string, number>; to_approve: number; inbox_to_approve: number; scheduled: number; waiting_slot: number;
  sent_24h: number; max_per_day: number; replies_7d: number; paused: boolean; gmail: boolean; gmail_error: string | null;
};
type Log = { id: number; at: string; module: string; action: string; message: string; outcome: string | null; level: string };

function Card({ n, label, hint, href, strong }: { n: number | undefined; label: string; hint: string; href: string; strong?: boolean }) {
  return (
    <Link href={href} className={`flex flex-col gap-0.5 rounded border bg-panel px-3 py-2.5 hover:border-muted ${strong && n ? "border-accent/60" : "border-line"}`}>
      <span className={`font-mono text-xl ${strong && n ? "text-accent" : ""}`}>{n ?? "–"}</span>
      <span>{label}</span>
      <span className="text-[11px] text-muted">{hint}</span>
    </Link>
  );
}

export default function Inicio() {
  const h = useApi<Home>("/api/home");
  const logs = useApi<Log[]>("/api/logs?limit=8");
  const d = h.data;
  return (
    <Page title="Qué hacer hoy" sub="Lo que necesita tu atención y lo que la app hará sola.">
      <ErrorLine error={h.error} />
      {d?.paused && <p className="rounded border border-bad/40 px-3 py-2 text-bad">Los envíos están en pausa (por ti o por rebotes). Reactívalos en <Link className="underline" href="/ajustes">Ajustes</Link>.</p>}
      {d && (!d.gmail || d.gmail_error) && (
        <div className="flex flex-col gap-2 rounded border border-bad/60 px-3 py-2">
          <p className="text-bad"><b>Gmail está desconectado.</b> No sale ningún correo: los aprobados esperan y saldrán solos en cuanto lo reconectes.
            {d.gmail_error && <span className="text-muted"> ({d.gmail_error})</span>}</p>
          <ReconnectGmail onDone={h.reload} />
        </div>
      )}

      <h2 className="text-[11px] uppercase tracking-wider text-muted">Necesita tu atención</h2>
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Card strong n={d?.to_approve} label="Correos por aprobar" hint="Léelos, edítalos si quieres y apruébalos" href="/empresas#PENDING" />
        <Card strong n={d?.inbox_to_approve} label="Respuestas y seguimientos" hint="Borradores en la bandeja, esperando tu aprobación" href="/bandeja" />
        <Card n={d?.stages.NO_CONTACT} label="Sin contacto" hint="Busca su correo y añádelo, o escríbeles por LinkedIn" href="/empresas#NO_CONTACT" />
        <Card n={d?.stages.MANUAL} label="Solo formulario" hint="Genera el texto, pégalo en su web y márcalo como enviado" href="/empresas#MANUAL" />
      </div>

      <h2 className="text-[11px] uppercase tracking-wider text-muted">La app se encarga</h2>
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Card n={d?.scheduled} label="★ Programados" hint="Salen solos en menos de 60 min; puedes cancelarlos" href="/empresas#PENDING" />
        <Card n={d?.waiting_slot} label="Aprobados en cola" hint="Esperan hueco en el límite de envíos" href="/empresas#PENDING" />
        <Card n={d?.sent_24h} label={`Enviados en 24 h (máx. ${d?.max_per_day ?? "…"})`} hint="Correos y seguimientos" href="/empresas#SENT" />
        <Card n={d?.stages.READY} label="Listas para redactar" hint="Cada mañana se redactan las siguientes, ★ primero" href="/empresas#READY" />
      </div>

      <Panel title="Empresas por estado">
        <div className="flex flex-wrap gap-2">
          {STAGES.map(([k, label, tone]) => (
            <Link key={k} href={`/empresas#${k}`} className="hover:opacity-80"><Tag tone={tone}>{label} · {d?.stages[k] ?? "…"}</Tag></Link>
          ))}
        </div>
        {d && d.replies_7d > 0 && <p className="mt-2"><Link className="text-ok underline" href="/bandeja">{d.replies_7d} respuestas esta semana →</Link></p>}
      </Panel>

      <Panel title="Últimos movimientos" right={<Link href="/ajustes#actividad" className="text-xs text-muted hover:text-text">todo →</Link>}>
        <Table rows={logs.data} empty="Todavía no hay actividad." cols={[
          { key: "at", label: "Cuándo", render: (r) => <span className="font-mono text-muted">{fmt(r.at)}</span> },
          { key: "message", label: "Qué", render: (r) => <span className={r.level === "ERROR" ? "text-bad" : ""}>{r.message}</span> },
        ]} />
      </Panel>
    </Page>
  );
}
