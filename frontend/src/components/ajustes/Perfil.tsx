"use client";
import { useEffect, useState } from "react";
import { Btn, ErrorLine, Panel, Table, Tag } from "@/components/ui";
import { api } from "@/lib/api";
import { useApi } from "@/lib/useApi";

type Profile = Record<string, unknown> & { languages: { name: string; level: string | null; verified: boolean }[]; links: Record<string, string> };
type Row = Record<string, unknown> & { id: number; verified: boolean; source: string };

const TEXT: [string, string][] = [["full_name", "Nombre completo"], ["email", "Correo"], ["phone", "Teléfono"], ["location", "Ciudad"],
  ["degree", "Grado"], ["university", "Universidad"], ["academic_year", "Curso"], ["internship_type", "Tipo de prácticas"]];
const SECTIONS: [string, string, [string, string][]][] = [
  ["skills", "Habilidades", [["name", "nombre"], ["category", "tipo"], ["level", "nivel"]]],
  ["experiences", "Experiencia", [["title", "puesto"], ["organization", "empresa"], ["start_date", "inicio"], ["end_date", "fin"], ["description", "descripción"]]],
  ["projects", "Proyectos", [["name", "nombre"], ["description", "descripción"], ["technologies", "tecnologías (separadas por comas)"], ["url", "enlace"]]],
  ["education", "Formación", [["institution", "centro"], ["degree", "título"], ["field", "especialidad"], ["start_date", "inicio"], ["end_date", "fin"], ["grade", "nota"]]],
];

export function Perfil() {
  const { data, error, setData } = useApi<Profile>("/api/profile");
  const [saved, setSaved] = useState<string | null>(null);
  async function save() {
    if (!data) return;
    try { setData(await api<Profile>("/api/profile", { method: "PUT", body: JSON.stringify(data) })); setSaved("Guardado."); }
    catch (e) { setSaved((e as Error).message); }
  }
  const set = (k: string, v: unknown) => data && setData({ ...data, [k]: v });
  return (
    <div className="flex flex-col gap-4">
      <ErrorLine error={error} />
      <p className="text-muted">Los correos solo usan lo que está verificado (de tu CV o añadido por ti aquí). Nada más.</p>
      {data && (
        <Panel title="Datos básicos" right={<div className="flex items-center gap-2">{saved && <span className="text-xs text-muted">{saved}</span>}<Btn kind="primary" onClick={save}>Guardar perfil</Btn></div>}>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            {TEXT.map(([k, label]) => (
              <label key={k} className="flex flex-col gap-1 text-muted">{label}
                <input value={(data[k] as string) ?? ""} onChange={(e) => set(k, e.target.value || null)} />
              </label>
            ))}
            <label className="flex flex-col gap-1 text-muted">Año de graduación
              <input type="number" value={(data.graduation_year as number) ?? ""} onChange={(e) => set("graduation_year", e.target.value ? +e.target.value : null)} />
            </label>
            <label className="flex flex-col gap-1 text-muted">Disponible desde
              <input type="date" value={(data.availability_from as string) ?? ""} onChange={(e) => set("availability_from", e.target.value || null)} />
            </label>
            <label className="col-span-2 flex flex-col gap-1 text-muted">Enlaces (web, GitHub, LinkedIn), uno por línea
              <textarea rows={3} value={Object.values(data.links ?? {}).join("\n")}
                onChange={(e) => set("links", Object.fromEntries(e.target.value.split("\n").map((s) => s.trim()).filter(Boolean).map((u, i) => [`link${i + 1}`, u])))} />
            </label>
            <label className="col-span-2 flex flex-col gap-1 text-muted">Intereses, uno por línea
              <textarea rows={4} value={((data.interests as string[]) ?? []).join("\n")} onChange={(e) => set("interests", e.target.value.split("\n").map((s) => s.trim()).filter(Boolean))} />
            </label>
            <label className="col-span-2 flex flex-col gap-1 text-muted">Idiomas («Inglés: C1»; el nivel que escribas aquí cuenta como confirmado)
              <textarea rows={4} value={data.languages.map((l) => `${l.name}: ${l.level ?? ""}`).join("\n")}
                onChange={(e) => set("languages", e.target.value.split("\n").filter(Boolean).map((line) => {
                  const [name, level] = line.split(":").map((s) => s.trim());
                  return { name, level: level || null, verified: !!level };
                }))} />
            </label>
            <label className="col-span-2 flex flex-col gap-1 text-muted">Resumen en español
              <textarea rows={3} value={(data.summary_es as string) ?? ""} onChange={(e) => set("summary_es", e.target.value || null)} />
            </label>
            <label className="col-span-2 flex flex-col gap-1 text-muted">Resumen en inglés
              <textarea rows={3} value={(data.summary_en as string) ?? ""} onChange={(e) => set("summary_en", e.target.value || null)} />
            </label>
          </div>
        </Panel>
      )}
      {SECTIONS.map(([kind, title, fields]) => <Section key={kind} kind={kind} title={title} fields={fields} />)}
    </div>
  );
}

function Section({ kind, title, fields }: { kind: string; title: string; fields: [string, string][] }) {
  const { data, error, reload } = useApi<Row[]>(`/api/profile/${kind}`);
  const blank = () => Object.fromEntries(fields.map(([f]) => [f, ""]));
  const [form, setForm] = useState<Record<string, string>>(blank);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => setErr(error), [error]);
  async function add() {
    const body: Record<string, unknown> = Object.fromEntries(Object.entries(form).map(([k, v]) => [k, v.trim() || null]));
    if (kind === "projects") body.technologies = form.technologies ? form.technologies.split(",").map((s) => s.trim()).filter(Boolean) : [];
    try { await api(`/api/profile/${kind}`, { method: "POST", body: JSON.stringify(body) }); setForm(blank()); setErr(null); reload(); }
    catch (e) { setErr((e as Error).message); }
  }
  async function remove(id: number) {
    if (!confirm("¿Borrar esta entrada?")) return;
    await api(`/api/profile/${kind}/${id}`, { method: "DELETE" });
    reload();
  }
  return (
    <Panel title={title}>
      <ErrorLine error={err} />
      <Table rows={data} empty="Nada todavía: importa tu CV o añádelo abajo." cols={[
        ...fields.map(([f, label]) => ({ key: f, label, render: (r: Row) => Array.isArray(r[f]) ? (r[f] as string[]).join(", ") : String(r[f] ?? "—") })),
        { key: "source", label: "origen", render: (r: Row) => <Tag tone={r.verified ? "ok" : "accent"}>{r.verified ? (r.source === "cv" ? "CV" : "tú") : "sin verificar"}</Tag> },
        { key: "x", label: "", render: (r: Row) => <button className="text-muted hover:text-bad" onClick={() => remove(r.id)}>borrar</button> },
      ]} />
      <div className="mt-3 flex items-end gap-2 border-t border-line pt-3">
        {fields.map(([f, label]) => (
          <label key={f} className="flex flex-1 flex-col gap-1 text-[11px] text-muted">{label}
            <input value={form[f]} onChange={(e) => setForm({ ...form, [f]: e.target.value })} />
          </label>
        ))}
        <Btn onClick={add}>Añadir</Btn>
      </div>
    </Panel>
  );
}
