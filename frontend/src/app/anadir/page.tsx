"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { Btn, CATEGORY, ErrorLine, Page, Panel, Table, Tag, fmt } from "@/components/ui";
import { api } from "@/lib/api";
import { useApi } from "@/lib/useApi";

type PasteRes = { added: boolean; title: string; company: string; publisher: string; is_agency: boolean; location: string;
  modality: string; type: string; favorite: boolean };
type Seed = { id: number; name: string; category: string | null; verified: boolean };
type BulkRow = { name: string; website: string | null; new: boolean; website_from: string };
type Run = { id: number; module: string; status: string; started_at: string; finished_at: string | null; items_found: number; items_new: number; error: string | null };

const MODULE: Record<string, string> = {
  company_seeds: "semillas", startup_valencia: "startups de Valencia", company_expand: "empresas parecidas", google_maps: "Google Maps",
  company_verify: "verificar webs", company_score: "puntuar", contacts: "buscar correos", analyze: "analizar", documents: "redactar correos",
  outreach: "enviar a aprobación", followups: "seguimientos", gmail_monitor: "revisar Gmail", approved_backlog: "enviar aprobados",
  daily_report: "resumen diario", dataset: "ofertas públicas", ats_jobs: "ofertas de empresas", aggregators: "portales de empleo",
  expire: "caducar ofertas", score: "puntuar ofertas", signals: "señales", ats_detect: "detectar portales",
};
const ACTIONS: [string, string, string][] = [
  ["discover_companies", "Buscar empresas nuevas", "Semillas, startups de Valencia, empresas parecidas a tus semillas y Google Maps. Cada una se verifica en su propia web."],
  ["verify_companies", "Verificar y buscar correos", "Lee la web de las siguientes empresas pendientes y busca su correo público."],
  ["generate_documents", "Redactar correos ahora", "Redacta los siguientes correos (★ primero, máximo 5) y los deja por aprobar."],
  ["gmail_monitor", "Revisar Gmail", "Trae respuestas y rebotes, y prepara borradores de respuesta."],
];

export default function Anadir() {
  return (
    <Page title="Añadir empresas" sub="Todo lo que entra aquí pasa por lo mismo: verificar su web, ver si encaja, buscar un correo y puntuarla.">
      <div className="grid gap-4 xl:grid-cols-2">
        <PasteJob />
        <div className="flex flex-col gap-4">
          <BulkAdd />
          <Seeds />
        </div>
      </div>
      <Auto />
    </Page>
  );
}

function PasteJob() {
  const [txt, setTxt] = useState("");
  const [url, setUrl] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [res, setRes] = useState<PasteRes | null>(null);
  async function save() {
    setBusy(true); setErr(null); setRes(null);
    try {
      setRes(await api<PasteRes>("/api/jobs/paste", { method: "POST", body: JSON.stringify({ text: txt, ...(url.trim() && { url: url.trim() }) }) }));
      setTxt(""); setUrl("");
    } catch (e) { setErr((e as Error).message); }
    setBusy(false);
  }
  return (
    <Panel title="Pegar un anuncio de empleo (LinkedIn, InfoJobs…)">
      <p className="mb-2 text-muted">En el anuncio: <b>Ctrl+A</b>, <b>Ctrl+C</b>. Aquí: <b>Ctrl+V</b>. La empresa entra como ★ favorita y se le escribe primero.
        El anuncio solo sirve como prueba de que contrata: el correo pide prácticas, no ese puesto. Las agencias de selección se detectan y no se contactan.
        La app no visita esa web: solo lee lo que pegas.</p>
      <textarea rows={10} placeholder="Pega aquí el anuncio completo…" value={txt} onChange={(e) => setTxt(e.target.value)} />
      <div className="mt-2 flex gap-2">
        <input placeholder="Enlace del anuncio (opcional)" value={url} onChange={(e) => setUrl(e.target.value)} />
        <Btn kind="primary" onClick={save} disabled={busy || txt.trim().length < 80}>{busy ? "Leyendo…" : "Añadir"}</Btn>
      </div>
      <ErrorLine error={err} />
      {res && (
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <Tag tone={res.added ? "ok" : "muted"}>{res.added ? "añadida" : "ya la tenías"}</Tag>
          <span><b>{res.company}</b>{res.favorite && " ★"} <span className="text-muted">· {res.title} · {res.location}</span></span>
          {res.is_agency && <Tag tone="bad">publicado por la agencia {res.publisher}{res.company === res.publisher && " (sin cliente indicado: no se contacta)"}</Tag>}
          <Link className="text-accent underline" href="/empresas#NEW">verla →</Link>
        </div>
      )}
    </Panel>
  );
}

function BulkAdd() {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [rows, setRows] = useState<BulkRow[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  async function go() {
    setBusy(true); setErr(null);
    try { setRows(await api<BulkRow[]>("/api/companies/bulk", { method: "POST", body: JSON.stringify({ text }) })); setText(""); }
    catch (e) { setErr((e as Error).message); }
    setBusy(false);
  }
  return (
    <Panel title="Añadir a mano" right={<Btn kind="primary" onClick={go} disabled={busy || !text.trim()}>{busy ? "Añadiendo…" : "Añadir"}</Btn>}>
      <p className="mb-2 text-muted">Una por línea: el nombre, o «Nombre, web». Si no pones la web, se busca sola.</p>
      <textarea rows={4} value={text} onChange={(e) => setText(e.target.value)} placeholder={["Acme Software", "Globex Cloud", "Initech, https://initech.example"].join("\n")} />
      <ErrorLine error={err} />
      {rows && (
        <ul className="mt-2 flex flex-col gap-0.5">
          {rows.map((r) => (
            <li key={r.name}><Tag tone={r.new ? "ok" : "muted"}>{r.new ? "añadida" : "ya la tenías"}</Tag> {r.name}{" "}
              <span className="text-muted">{r.website ?? "web no encontrada"}</span></li>
          ))}
        </ul>
      )}
    </Panel>
  );
}

function Seeds() {
  const { data, reload } = useApi<Seed[]>("/api/companies?seeds_only=true&limit=100");
  const [name, setName] = useState("");
  const [site, setSite] = useState("");
  const [err, setErr] = useState<string | null>(null);
  async function add() {
    try { await api("/api/companies/seed", { method: "POST", body: JSON.stringify({ name, website: site || null }) }); setName(""); setSite(""); setErr(null); reload(); }
    catch (e) { setErr((e as Error).message); }
  }
  async function remove(id: number) { await api(`/api/companies/${id}/seed`, { method: "DELETE" }); reload(); }
  return (
    <Panel title="Empresas semilla: se buscan otras parecidas">
      <div className="mb-2 flex flex-wrap gap-1.5">
        {(data ?? []).map((s) => (
          <span key={s.id} className="inline-flex items-center gap-1 rounded border border-line px-2 py-0.5">
            {s.name}<span className="text-[11px] text-muted">{s.verified ? `· ${s.category ? CATEGORY[s.category] ?? "" : ""}` : "· sin verificar"}</span>
            <button className="text-muted hover:text-bad" title="Quitar semilla" onClick={() => remove(s.id)}>×</button>
          </span>
        ))}
      </div>
      <div className="flex gap-2">
        <input value={name} onChange={(e) => setName(e.target.value)} placeholder="Empresa, p. ej. Acme Software" />
        <input value={site} onChange={(e) => setSite(e.target.value)} placeholder="Web (opcional)" />
        <Btn onClick={add} disabled={!name}>Añadir</Btn>
      </div>
      <ErrorLine error={err} />
    </Panel>
  );
}

function Auto() {
  const runs = useApi<Run[]>("/api/discovery/runs?limit=25");
  const [msg, setMsg] = useState<string | null>(null);
  const running = runs.data?.some((r) => r.status === "RUNNING");
  useEffect(() => {
    if (!running) return;
    const t = setInterval(runs.reload, 4000);
    return () => clearInterval(t);
  }, [running, runs.reload]);
  async function start(name: string, label: string) {
    try { await api(`/api/discovery/run/${name}`, { method: "POST" }); setMsg(`«${label}» en marcha.`); setTimeout(runs.reload, 800); }
    catch (e) { setMsg((e as Error).message); }
  }
  return (
    <Panel title="Búsqueda automática (también se hace sola cada día)">
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        {ACTIONS.map(([name, label, help]) => (
          <div key={name} className="flex flex-col gap-2 rounded border border-line p-3">
            <div className="flex items-center justify-between gap-2"><span className="font-medium">{label}</span><Btn kind="primary" onClick={() => start(name, label)}>Ejecutar</Btn></div>
            <p className="text-[11px] text-muted">{help}</p>
          </div>
        ))}
      </div>
      {msg && <p className="mt-2 font-mono text-xs text-muted">{msg}</p>}
      <div className="mt-3">
        <Table rows={runs.data} empty="Todavía no se ha ejecutado nada." cols={[
          { key: "started_at", label: "Inicio", render: (r) => <span className="font-mono text-muted">{fmt(r.started_at)}</span> },
          { key: "module", label: "Paso", render: (r) => MODULE[r.module] ?? r.module },
          { key: "status", label: "Estado", render: (r) => <Tag tone={r.status === "OK" ? "ok" : r.status === "FAILED" ? "bad" : "accent"}>
            {{ OK: "hecho", FAILED: "falló", RUNNING: "en marcha", PARTIAL: "a medias" }[r.status] ?? r.status}</Tag> },
          { key: "items", label: "Encontrados / nuevos", render: (r) => <span className="font-mono">{r.items_found} / {r.items_new}</span> },
          { key: "error", label: "Notas", render: (r) => r.error ? <span className="text-bad">{r.error.split("\n")[0]}</span> : "—" },
        ]} />
      </div>
    </Panel>
  );
}
