"use client";
import { useState } from "react";
import { ReconnectGmail } from "@/components/GmailConnect";
import { Btn, ErrorLine, GmailSetup, Panel, Table, Tag, fmt } from "@/components/ui";
import { api } from "@/lib/api";
import { useApi } from "@/lib/useApi";

type Health = { database: boolean; integrations: Record<string, boolean> };
type Log = { id: number; at: string; module: string; action: string; level: string; message: string; outcome: string | null; external: boolean };

const SERVICE: Record<string, [string, string]> = {
  llm: ["IA que redacta (Ollama, Claude o Gemini)", "LLM_PROVIDER, LLM_MODEL y ANTHROPIC_API_KEY o GEMINI_API_KEY en .env"],
  gmail_client: ["Cliente de Gmail", "secrets/google_client.json (mira el panel de Gmail)"],
  web_search: ["Búsqueda web (Tavily)", "SEARCH_PROVIDER=tavily y SEARCH_API_KEY en .env (1.000 gratis al mes)"],
  google_maps: ["Google Maps", "Opcional: GOOGLE_MAPS_API_KEY en .env"],
  adzuna: ["Adzuna (ofertas)", "Opcional: ADZUNA_APP_ID y ADZUNA_APP_KEY en .env"],
  infojobs: ["InfoJobs (ofertas)", "Opcional: INFOJOBS_CLIENT_ID y SECRET en .env"],
  token_encryption: ["Cifrado de credenciales", "SECRET_KEY en .env"],
};
const OUTCOME: Record<string, [string, "ok" | "bad" | "muted"]> = {
  OK: ["hecho", "ok"], FAILED: ["falló", "bad"], BLOCKED: ["bloqueado", "bad"], QUEUED: ["en cola", "muted"], DEFERRED: ["aplazado", "muted"], PENDING: ["en curso", "muted"],
};

export function Servicios() {
  const h = useApi<Health>("/api/health");
  const g = useApi<{ connected: boolean; ok: boolean; error: string | null; account: string | null }>("/api/gmail/status");
  const [to, setTo] = useState("");
  const [res, setRes] = useState<string | null>(null);
  async function test() {
    try { const r = await api<{ status: string }>("/api/gmail/test", { method: "POST", body: JSON.stringify({ to }) }); setRes(`Resultado: ${r.status}`); }
    catch (e) { setRes((e as Error).message); }
  }
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Panel title="Servicios">
        <ErrorLine error={h.error} />
        <ul className="flex flex-col gap-1.5">
          {Object.entries(h.data?.integrations ?? {}).map(([k, ok]) => (
            <li key={k} className="flex items-center justify-between gap-3">
              <span>{SERVICE[k]?.[0] ?? k}</span>
              {ok ? <Tag tone="ok">configurado</Tag> : <span className="text-right text-[11px] text-muted">{SERVICE[k]?.[1]}</span>}
            </li>
          ))}
          <li className="flex justify-between"><span>Base de datos</span><Tag tone={h.data?.database ? "ok" : "bad"}>{h.data?.database ? "conectada" : "caída"}</Tag></li>
        </ul>
      </Panel>
      <Panel title="Gmail">
        {g.data?.connected && g.data.ok && <p>Conectado como <span className="font-mono">{g.data.account}</span> <Tag tone="ok">funciona</Tag></p>}
        {g.data?.connected && !g.data.ok && <p className="text-bad">Desconectado: {g.data.error}</p>}
        {g.data && !g.data.connected && <GmailSetup />}
        {g.data && <div className="mt-2"><ReconnectGmail onDone={g.reload} label={g.data.connected ? "Reconectar Gmail" : "Conectar Gmail"} /></div>}
        <p className="mt-2 text-[11px] text-muted">Mientras tu proyecto de Google esté en modo «Testing», Google retira el permiso cada ~7 días. En modo «En producción» deja de caducar (docs/GUIDE.md, sección 7).</p>
        <div className="mt-3 flex items-end gap-2">
          <label className="flex flex-1 flex-col gap-1 text-[11px] text-muted">Enviar un correo de prueba a<input type="email" value={to} onChange={(e) => setTo(e.target.value)} /></label>
          <Btn onClick={test} disabled={!to}>Enviar prueba</Btn>
        </div>
        {res && <p className="mt-2 font-mono text-xs text-muted">{res}</p>}
      </Panel>
    </div>
  );
}

export function Actividad() {
  const [externalOnly, setExternalOnly] = useState(false);
  const { data, error } = useApi<Log[]>(`/api/logs?limit=500${externalOnly ? "&external=true" : ""}`);
  return (
    <Panel title="Registro de actividad" right={<label className="flex items-center gap-2 text-muted"><input type="checkbox" checked={externalOnly} onChange={(e) => setExternalOnly(e.target.checked)} />solo envíos</label>}>
      <ErrorLine error={error} />
      <p className="mb-2 text-muted">Todo lo que hace la app queda apuntado aquí; cada envío se anota antes y después de salir.</p>
      <Table rows={data} empty="Sin entradas." cols={[
        { key: "at", label: "Cuándo", render: (r) => <span className="font-mono text-muted">{fmt(r.at)}</span> },
        { key: "message", label: "Qué", render: (r) => <span className={r.level === "ERROR" ? "text-bad" : ""}>{r.message}</span> },
        { key: "module", label: "Parte", render: (r) => <span className="text-muted">{r.module} · {r.action}</span> },
        { key: "outcome", label: "Resultado", render: (r) => r.outcome ? <Tag tone={OUTCOME[r.outcome]?.[1] ?? "muted"}>{OUTCOME[r.outcome]?.[0] ?? r.outcome}</Tag> : "—" },
      ]} />
    </Panel>
  );
}
