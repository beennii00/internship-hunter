"use client";
import { useState } from "react";
import { api } from "@/lib/api";
import { Btn, ErrorLine, Tag, fmt } from "./ui";

export type Approval = {
  id: number; action_type: string; status: string; destination: string | null; company: string | null; company_id: number | null;
  payload: { to?: string; subject?: string; body?: string };
  attachments: { document_id: number; filename: string }[];
  policy_reason: string | null; created_at: string; decided_at: string | null; decided_note: string | null; not_before: string | null;
};

const KIND: Record<string, string> = {
  EMAIL_SEND_OUTREACH: "Correo pidiendo prácticas", EMAIL_SEND_FOLLOWUP: "Seguimiento", EMAIL_REPLY: "Respuesta", EMAIL_SEND_TEST: "Correo de prueba",
};

/** One email waiting for you: read it, edit it, approve or reject it; a scheduled ★ email can be cancelled. */
export function ApprovalCard({ a, onDone }: { a: Approval; onDone: () => void }) {
  const [subject, setSubject] = useState(a.payload.subject ?? "");
  const [body, setBody] = useState(a.payload.body ?? "");
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const edited = subject !== (a.payload.subject ?? "") || body !== (a.payload.body ?? "");
  const scheduled = a.status === "APPROVED" && a.not_before && new Date(a.not_before.endsWith("Z") || a.not_before.includes("+") ? a.not_before : `${a.not_before}Z`) > new Date();

  async function call(path: string, payload: object) {
    setErr(null);
    try { return await api<{ execution?: { status: string; reason?: string } }>(path, { method: "POST", body: JSON.stringify(payload) }); }
    catch (e) { setErr((e as Error).message); return null; }
  }
  async function approve(trust: boolean) {
    if (edited && !(await call(`/api/approvals/${a.id}/edit`, { subject, body }))) return;
    const r = await call(`/api/approvals/${a.id}/approve`, { trust_destination: trust });
    if (!r) return;
    const s = r.execution?.status;
    setMsg(s === "OK" ? "Enviado." : s === "FAILED" ? `No se pudo enviar: ${r.execution?.reason ?? ""}`
      : "Aprobado: saldrá solo en cuanto haya hueco en el límite de envíos.");
    onDone();
  }
  async function reject() {
    const note = prompt(scheduled || a.status === "APPROVED" ? "¿Por qué cancelas el envío? (opcional)" : "¿Por qué lo rechazas? (opcional)");
    if (note === null) return;
    if (await call(`/api/approvals/${a.id}/reject`, { note })) onDone();
  }
  async function save() {
    if (await call(`/api/approvals/${a.id}/edit`, { subject, body })) { setMsg("Texto guardado."); onDone(); }
  }

  const open = a.status === "PENDING" || a.status === "APPROVED";
  return (
    <div className="flex flex-col gap-2 rounded border border-line p-3">
      <div className="flex flex-wrap items-center gap-2">
        <Tag tone="accent">{KIND[a.action_type] ?? a.action_type}</Tag>
        {a.status === "PENDING" && <Tag>espera tu aprobación</Tag>}
        {scheduled && <Tag tone="accent">★ sale solo el {fmt(a.not_before)}</Tag>}
        {a.status === "APPROVED" && !scheduled && <Tag tone="ok">aprobado · esperando hueco de envío</Tag>}
        {a.status === "EXECUTED" && <Tag tone="ok">enviado</Tag>}
        {a.status === "REJECTED" && <Tag tone="bad">rechazado</Tag>}
        <span className="ml-auto font-mono text-[11px] text-muted">{fmt(a.created_at)}</span>
      </div>
      <div className="text-muted">Para: <span className="font-mono text-text">{a.payload.to ?? a.destination}</span>
        {a.attachments.length > 0 && <> · adjunto: {a.attachments.map((d) => d.filename).join(", ")}</>}</div>
      {open ? (<>
        <input value={subject} onChange={(e) => setSubject(e.target.value)} aria-label="Asunto" />
        <textarea rows={12} value={body} onChange={(e) => setBody(e.target.value)} aria-label="Texto del correo" />
      </>) : (<>
        <div className="font-medium">{a.payload.subject}</div>
        <pre className="whitespace-pre-wrap font-sans text-muted">{a.payload.body}</pre>
      </>)}
      {a.decided_note && <p className="text-muted">Tu nota: {a.decided_note}</p>}
      <ErrorLine error={err} />
      {msg && <p className="text-xs text-ok">{msg}</p>}
      {a.status === "PENDING" && (
        <div className="flex flex-wrap gap-2">
          <Btn kind="primary" onClick={() => approve(false)}>{edited ? "Guardar y aprobar" : "Aprobar y enviar"}</Btn>
          <Btn onClick={() => approve(true)} title="Los próximos correos a este dominio saldrán sin pedirte aprobación">Aprobar y confiar en este dominio</Btn>
          {edited && <Btn onClick={save}>Solo guardar</Btn>}
          <Btn kind="danger" onClick={reject}>Rechazar</Btn>
        </div>
      )}
      {a.status === "APPROVED" && (
        <div className="flex flex-wrap gap-2">
          {edited && <Btn onClick={save}>Guardar cambios</Btn>}
          <Btn kind="danger" onClick={reject}>Cancelar envío</Btn>
        </div>
      )}
    </div>
  );
}
