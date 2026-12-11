"use client";
import { useState } from "react";
import { Btn, ErrorLine, Panel } from "@/components/ui";
import { api } from "@/lib/api";
import { useApi } from "@/lib/useApi";

type Settings = Record<string, unknown> & { schedules: Record<string, string> };

const SWITCHES: [string, string, string][] = [
  ["automation_paused", "Pausar todo", "Botón de emergencia: no sale ningún correo hasta que lo desactives."],
  ["outreach_paused", "Envíos en pausa por rebotes", "Se activa solo si rebotan 2 correos seguidos. Revisa las direcciones y desactívalo."],
  ["notifications", "Avisos de Windows", "Te avisa cuando una empresa responde, cuando hay correos por aprobar, cuando un ★ queda programado y si Gmail se desconecta."],
  ["autosend_favorites", "Envío automático a ★ favoritas", "Su primer correo sale solo a los 60 minutos si pasa todos los controles. Puedes cancelarlo antes."],
];
const NUMBERS: [string, string][] = [["max_emails_per_day", "Correos al día (máx.)"], ["max_emails_per_hour", "Correos por hora (máx.)"],
  ["followup_after_days", "Días hasta el seguimiento"]];
const SCHEDULE: Record<string, string> = {
  discover_jobs: "Buscar anuncios (señales de que contratan)", discover_companies: "Buscar empresas nuevas", research_contacts: "Buscar correos",
  analyze_opportunities: "Puntuar empresas", generate_documents: "Redactar correos", process_followups: "Preparar seguimientos",
};

export function useSettings() {
  const s = useApi<Settings>("/api/settings");
  const [msg, setMsg] = useState<string | null>(null);
  async function put(key: string, value: unknown) {
    try { await api(`/api/settings/${key}`, { method: "PUT", body: JSON.stringify({ value }) }); setMsg("Guardado."); s.reload(); }
    catch (e) { setMsg((e as Error).message); }
  }
  return { s, put, msg };
}

export function Envio() {
  const { s, put, msg } = useSettings();
  const d = s.data;
  if (!d) return <ErrorLine error={s.error} />;
  const areas = (d.outreach_areas as string[]) ?? ["VALENCIA"];
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      {msg && <p className="font-mono text-xs text-muted lg:col-span-2">{msg}</p>}
      <Panel title="Envíos">
        {SWITCHES.map(([k, label, help]) => (
          <label key={k} className="flex items-start gap-2 py-1">
            <input className="mt-0.5" type="checkbox" checked={!!d[k]} onChange={(e) => put(k, e.target.checked)} />
            <span><span className={k === "automation_paused" && d[k] ? "text-bad" : ""}>{label}</span><br /><span className="text-[11px] text-muted">{help}</span></span>
          </label>
        ))}
        <div className="mt-3 grid grid-cols-3 gap-2">
          {NUMBERS.map(([k, label]) => <NumberField key={k} k={k} label={label} value={d[k] as number} onSave={put} />)}
        </div>
        <p className="mt-2 text-[11px] text-muted">Seguimiento: uno solo. Si tampoco contestan, la empresa pasa a «Cerrada» al doble de días.</p>
      </Panel>
      <Panel title="A qué empresas se escribe">
        {(["VALENCIA", "REMOTE"] as const).map((k) => (
          <label key={k} className="flex items-center gap-2 py-0.5">
            <input type="checkbox" checked={areas.includes(k)} onChange={() => put("outreach_areas", areas.includes(k) ? areas.filter((x) => x !== k) : [...areas, k])} />
            {k === "VALENCIA" ? "Empresas en Valencia y alrededores" : "Empresas con sede en España que trabajan en remoto"}
          </label>
        ))}
        <p className="mt-3 mb-1 text-muted">Idioma de los correos</p>
        <select className="!w-64" value={d.application_language as string} onChange={(e) => put("application_language", e.target.value)}>
          <option value="es">Español (siempre)</option><option value="en">Inglés (siempre)</option><option value="auto">Automático (idioma de la empresa)</option>
        </select>
      </Panel>
      <ListField label="Dominios de confianza (sus correos salen sin pedirte aprobación)" value={d.approved_domains as string[]}
        onSave={(v) => put("approved_domains", v)} />
      <Panel title="Horarios (cada día, hora de España)">
        <Schedules value={d.schedules} onSave={(v) => put("schedules", v)} />
        <p className="mt-2 text-[11px] text-muted">Además, cada 5 minutos se envían los aprobados y cada 30 minutos se revisa Gmail. Si el PC estaba apagado, al encenderlo se hace lo que faltó.</p>
      </Panel>
    </div>
  );
}

function NumberField({ k, label, value, onSave }: { k: string; label: string; value: number; onSave: (k: string, v: number) => void }) {
  const [v, setV] = useState(String(value));
  return (
    <label className="flex flex-col gap-1 text-[11px] text-muted">{label}
      <input type="number" min={0} value={v} onChange={(e) => setV(e.target.value)} onBlur={() => +v !== value && onSave(k, +v)} />
    </label>
  );
}

function ListField({ label, value, onSave }: { label: string; value: string[]; onSave: (v: string[]) => void }) {
  const [v, setV] = useState(value.join("\n"));
  return (
    <Panel title={label} right={<Btn onClick={() => onSave(v.split("\n").map((x) => x.trim()).filter(Boolean))}>Guardar</Btn>}>
      <textarea rows={5} value={v} onChange={(e) => setV(e.target.value)} placeholder="uno por línea, p. ej. empresa.com" />
    </Panel>
  );
}

function Schedules({ value, onSave }: { value: Record<string, string>; onSave: (v: Record<string, string>) => void }) {
  const [v, setV] = useState(value);
  return (
    <div className="grid grid-cols-2 gap-2">
      {Object.entries(v).map(([job, t]) => (
        <label key={job} className="flex items-center justify-between gap-2">
          <span className="text-muted">{SCHEDULE[job] ?? job}</span>
          <input className="!w-24" type="time" value={t} onChange={(e) => setV({ ...v, [job]: e.target.value })} />
        </label>
      ))}
      <div className="col-span-2"><Btn onClick={() => onSave(v)}>Guardar horarios</Btn></div>
    </div>
  );
}
