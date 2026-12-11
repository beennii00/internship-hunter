"use client";
import { useState } from "react";
import { ApprovalCard, type Approval } from "@/components/ApprovalCard";
import { Btn, Empty, ErrorLine, GmailSetup, H, Page, Panel, REPLY, Tag, fmt } from "@/components/ui";
import { api } from "@/lib/api";
import { useApi } from "@/lib/useApi";

type Msg = { id: number; from_addr: string; subject: string; snippet: string; body: string; sent_at: string; classification: string | null; company: string | null };

export default function Bandeja() {
  const inbox = useApi<Msg[]>("/api/inbox");
  const pending = useApi<Approval[]>("/api/approvals?status=PENDING");
  const gmail = useApi<{ connected: boolean; account: string | null }>("/api/gmail/status");
  const [openId, setOpenId] = useState<number | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const drafts = (pending.data ?? []).filter((a) => a.action_type !== "EMAIL_SEND_OUTREACH");
  const real = (inbox.data ?? []).filter((m) => m.classification !== "BOUNCE");

  async function check() {
    try { await api("/api/discovery/run/gmail_monitor", { method: "POST" }); setMsg("Revisando Gmail…"); setTimeout(() => { inbox.reload(); pending.reload(); setMsg(null); }, 6000); }
    catch (e) { setMsg((e as Error).message); }
  }

  return (
    <Page title="Bandeja" sub="Respuestas de las empresas y los borradores que la app ha preparado. Nada de esto sale sin tu aprobación."
      actions={<Btn kind="primary" onClick={check} disabled={gmail.data?.connected === false}>Revisar Gmail ahora</Btn>}>
      <ErrorLine error={inbox.error ?? pending.error} />
      {gmail.data && !gmail.data.connected && <Panel title="Gmail no está conectado"><GmailSetup /></Panel>}
      {msg && <p className="font-mono text-xs text-muted">{msg}</p>}

      <Panel title={`Por aprobar: respuestas y seguimientos (${drafts.length})`}>
        {!pending.data ? <p className="text-muted">Cargando…</p> : !drafts.length ? <Empty>Nada pendiente.</Empty> : (
          <div className="flex flex-col gap-3">
            {drafts.map((a) => (
              <div key={a.id}>
                <p className="mb-1 font-medium">{a.company ?? "—"}</p>
                <ApprovalCard a={a} onDone={pending.reload} />
              </div>
            ))}
          </div>
        )}
      </Panel>

      <Panel title="Recibidos" right={gmail.data?.account ? <span className="font-mono text-[11px] text-muted">{gmail.data.account}</span> : undefined}>
        {!inbox.data ? <p className="text-muted">Cargando…</p> : !real.length ? <Empty>Todavía no ha respondido nadie.</Empty> : real.map((m) => {
          const [label, tone] = REPLY[m.classification ?? ""] ?? ["sin clasificar", "muted"];
          return (
            <div key={m.id} className="border-b border-line/60 py-1.5">
              <button className="grid w-full grid-cols-[150px_160px_110px_1fr] items-baseline gap-2 text-left hover:bg-white/[0.02]" onClick={() => setOpenId(openId === m.id ? null : m.id)}>
                <span><Tag tone={tone}>{label}</Tag></span>
                <span className="truncate">{m.company ?? <span className="text-muted">{m.from_addr}</span>}</span>
                <span className="font-mono text-muted">{fmt(m.sent_at)}</span>
                <span className="truncate">{m.subject} <span className="text-muted">— {m.snippet}</span></span>
              </button>
              {openId === m.id && (
                <div className="mt-2 rounded border border-line p-2">
                  <p className="mb-1 text-muted">De {m.from_addr}</p>
                  <pre className="max-h-96 overflow-y-auto whitespace-pre-wrap font-sans">{m.body}</pre>
                </div>
              )}
            </div>
          );
        })}
        {(inbox.data ?? []).length > real.length && <><H>Rebotes</H><p className="text-muted">{(inbox.data ?? []).length - real.length} correo(s) rebotaron: esa dirección queda marcada como inválida.</p></>}
      </Panel>
    </Page>
  );
}
