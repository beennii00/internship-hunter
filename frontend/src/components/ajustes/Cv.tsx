"use client";
import { useState } from "react";
import { Btn, ErrorLine, Panel, Table, Tag, fmt } from "@/components/ui";
import { API, api } from "@/lib/api";
import { useApi } from "@/lib/useApi";

type Doc = { id: number; kind: string; language: string; filename: string; size: number; is_master: boolean; created_at: string };
type Parsed = Record<string, unknown> & { skills: { name: string }[]; experiences: { title: string; organization?: string }[]; projects: { name: string }[];
  education: { institution: string; degree?: string }[]; languages: { name: string; level?: string }[]; certifications: string[] };
type ParseResult = { parsed: Parsed; not_found_in_text: Record<string, string[]>; ignored_lines: string[] };

export function Cv() {
  const { data, error, reload } = useApi<Doc[]>("/api/documents");
  const [file, setFile] = useState<File | null>(null);
  const [lang, setLang] = useState("es");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [review, setReview] = useState<ParseResult | null>(null);
  const masters = (data ?? []).filter((d) => d.kind === "MASTER_CV");

  async function upload() {
    if (!file) return;
    const fd = new FormData();
    fd.append("file", file); fd.append("kind", "MASTER_CV"); fd.append("language", lang);
    try { await api("/api/documents", { method: "POST", body: fd }); setMsg(`Subido ${file.name}. Ahora pulsa «Leer CV».`); setFile(null); reload(); }
    catch (e) { setMsg((e as Error).message); }
  }
  async function parse(id: number) {
    setBusy(true); setMsg("Leyendo tu CV con la IA (unos segundos)…");
    try { setReview(await api<ParseResult>(`/api/documents/${id}/parse-cv`, { method: "POST" })); setMsg(null); }
    catch (e) { setMsg((e as Error).message); }
    setBusy(false);
  }
  async function importParsed() {
    if (!review) return;
    const nf = review.not_found_in_text, p = review.parsed;  // drop what is not literally in the CV text
    const body = {
      ...p,
      skills: p.skills.filter((s) => !nf.skills?.includes(s.name)),
      projects: p.projects.filter((s) => !nf.projects?.includes(s.name)),
      experiences: p.experiences.filter((e) => !e.organization || !nf.organizations?.includes(e.organization)),
      education: p.education.filter((e) => !nf.institutions?.includes(e.institution)),
      certifications: p.certifications.filter((c) => !nf.certifications?.includes(c)),
    };
    const r = await api<Record<string, number>>("/api/profile/import-cv", { method: "POST", body: JSON.stringify(body) });
    setMsg(`Importado al perfil: ${Object.entries(r).map(([k, v]) => `${v} ${k}`).join(", ")}`);
    setReview(null);
  }
  const flagged = review ? Object.values(review.not_found_in_text).flat() : [];

  return (
    <div className="flex flex-col gap-4">
      <ErrorLine error={error} />
      <Panel title="Tu CV">
        <p className="mb-2 text-muted">Tu CV original se guarda sin tocarlo. Los correos adjuntan un CV general generado a partir de tu perfil verificado.</p>
        <div className="flex items-end gap-2">
          <label className="flex flex-1 flex-col gap-1 text-muted">Archivo (PDF, DOCX o TXT)
            <input type="file" accept=".pdf,.docx,.txt,.md" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
          </label>
          <label className="flex w-32 flex-col gap-1 text-muted">Idioma
            <select value={lang} onChange={(e) => setLang(e.target.value)}><option value="es">Español</option><option value="en">Inglés</option></select>
          </label>
          <Btn kind="primary" onClick={upload} disabled={!file}>Subir</Btn>
        </div>
        {msg && <p className="mt-2 font-mono text-xs text-muted">{msg}</p>}
      </Panel>

      {review && (
        <Panel title="Revisa lo que se ha leído" right={<div className="flex gap-2"><Btn onClick={() => setReview(null)}>Descartar</Btn><Btn kind="primary" onClick={importParsed}>Importar al perfil</Btn></div>}>
          {review.ignored_lines.length > 0 && <p className="mb-3 text-bad">Líneas ignoradas (parecían instrucciones): {review.ignored_lines.join(" | ")}</p>}
          {flagged.length > 0 && <p className="mb-3 text-accent">No aparecen literalmente en tu CV, no se importan: {flagged.join(", ")}</p>}
          <div className="grid gap-3 md:grid-cols-2">
            <Block title="Habilidades" items={review.parsed.skills.map((s) => s.name)} flagged={flagged} />
            <Block title="Experiencia" items={review.parsed.experiences.map((e) => `${e.title}${e.organization ? ` — ${e.organization}` : ""}`)} flagged={flagged} />
            <Block title="Proyectos" items={review.parsed.projects.map((p) => p.name)} flagged={flagged} />
            <Block title="Formación" items={review.parsed.education.map((e) => `${e.degree ?? ""} ${e.institution}`)} flagged={flagged} />
            <Block title="Idiomas" items={review.parsed.languages.map((l) => `${l.name}${l.level ? `: ${l.level}` : ""}`)} flagged={flagged} />
            <Block title="Certificados" items={review.parsed.certifications} flagged={flagged} />
          </div>
        </Panel>
      )}

      <Panel title="CV guardados">
        <Table rows={masters} empty="Todavía no has subido tu CV." cols={[
          { key: "filename", label: "Archivo", render: (d) => <a className="hover:underline" href={`${API}/api/documents/${d.id}/file`}>{d.filename}</a> },
          { key: "language", label: "Idioma", render: (d) => (d.language === "es" ? "español" : "inglés") },
          { key: "size", label: "Tamaño", render: (d) => `${Math.round(d.size / 1024)} KB` },
          { key: "created_at", label: "Subido", render: (d) => fmt(d.created_at) },
          { key: "x", label: "", render: (d) => <Btn disabled={busy} onClick={() => parse(d.id)}>Leer CV y pasarlo al perfil</Btn> },
        ]} />
      </Panel>
    </div>
  );
}

function Block({ title, items, flagged }: { title: string; items: string[]; flagged: string[] }) {
  return (
    <div>
      <h3 className="mb-1 text-[11px] uppercase tracking-wider text-muted">{title}</h3>
      {items.length ? <ul className="flex flex-wrap gap-1">{items.map((i) => <li key={i}><Tag tone={flagged.some((f) => i.includes(f)) ? "bad" : "ok"}>{i}</Tag></li>)}</ul>
        : <p className="text-muted">—</p>}
    </div>
  );
}
