"use client";
import type { ReactNode } from "react";

export function Page({ title, sub, actions, children }: { title: string; sub?: string; actions?: ReactNode; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-4">
      <header className="flex items-end justify-between gap-4 border-b border-line pb-3">
        <div>
          <h1 className="text-base font-semibold tracking-tight">{title}</h1>
          {sub && <p className="text-muted">{sub}</p>}
        </div>
        <div className="flex gap-2">{actions}</div>
      </header>
      {children}
    </div>
  );
}

export function Panel({ title, children, right }: { title?: string; children: ReactNode; right?: ReactNode }) {
  return (
    <section className="rounded border border-line bg-panel">
      {title && (
        <div className="flex items-center justify-between gap-2 border-b border-line px-3 py-2">
          <h2 className="text-xs font-medium uppercase tracking-wider text-muted">{title}</h2>
          {right}
        </div>
      )}
      <div className="p-3">{children}</div>
    </section>
  );
}

export function Btn({ children, onClick, kind = "default", type = "button", disabled, title }: {
  children: ReactNode; onClick?: () => void; kind?: "default" | "primary" | "danger"; type?: "button" | "submit"; disabled?: boolean; title?: string;
}) {
  const k = {
    default: "border-line hover:border-muted",
    primary: "border-accent text-accent hover:bg-accent/10",
    danger: "border-bad text-bad hover:bg-bad/10",
  }[kind];
  return (
    <button type={type} title={title} disabled={disabled} onClick={onClick} className={`rounded border px-2.5 py-1 text-xs disabled:opacity-40 ${k}`}>
      {children}
    </button>
  );
}

export type Tone = "muted" | "ok" | "bad" | "accent";

export function Tag({ children, tone = "muted" }: { children: ReactNode; tone?: Tone }) {
  const c = { muted: "text-muted border-line", ok: "text-ok border-ok/40", bad: "text-bad border-bad/40", accent: "text-accent border-accent/40" }[tone];
  return <span className={`inline-block rounded border px-1.5 py-px font-mono text-[11px] ${c}`}>{children}</span>;
}

export function ErrorLine({ error }: { error: string | null }) {
  return error ? <p className="rounded border border-bad/40 px-3 py-2 text-bad">Error: {error}</p> : null;
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="py-6 text-center text-muted">{children}</p>;
}

export function H({ children }: { children: ReactNode }) {
  return <h4 className="mt-4 mb-1 text-[11px] uppercase tracking-wider text-muted">{children}</h4>;
}

export type Col<T> = { key: string; label: string; render?: (row: T) => ReactNode };

export function Table<T extends object>({ rows, cols, empty, onRow, selected }: {
  rows: T[] | null; cols: Col<T>[]; empty: string; onRow?: (row: T) => void; selected?: (row: T) => boolean;
}) {
  if (!rows) return <p className="text-muted">Cargando…</p>;
  if (!rows.length) return <Empty>{empty}</Empty>;
  return (
    <div className="overflow-x-auto">
      <table className="w-full border-collapse text-left">
        <thead>
          <tr className="border-b border-line text-[11px] uppercase tracking-wider text-muted">
            {cols.map((c) => <th key={c.key} className="px-2 py-1.5 font-medium">{c.label}</th>)}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i} onClick={onRow ? () => onRow(r) : undefined}
              className={`border-b border-line/60 ${onRow ? "cursor-pointer" : ""} ${selected?.(r) ? "bg-white/[0.05]" : "hover:bg-white/[0.02]"}`}>
              {cols.map((c) => (
                <td key={c.key} className="px-2 py-1.5 align-top">
                  {c.render ? c.render(r) : String((r as Record<string, unknown>)[c.key] ?? "—")}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function GmailSetup() {
  return (
    <ol className="list-decimal pl-5 text-muted">
      <li>Crea un cliente OAuth de Google de tipo <b>Escritorio</b> y guarda su JSON en <code className="font-mono">secrets/google_client.json</code></li>
      <li>Pon <code className="font-mono">SECRET_KEY</code> en <code className="font-mono">.env</code></li>
      <li>Ejecuta <code className="font-mono">cd backend; uv run python -m app.services.gmail auth</code></li>
    </ol>
  );
}

export const fmt = (d?: string | null) => (d ? new Date(d.endsWith("Z") || d.includes("+") ? d : `${d}Z`).toLocaleString("es-ES", { dateStyle: "short", timeStyle: "short" }) : "—");
export const score = (v: unknown) => (typeof v === "number" ? <span className="font-mono">{Math.round(v)}</span> : "—");

export const STAGES: [string, string, Tone][] = [
  ["PENDING", "Por aprobar", "accent"], ["READY", "Listas", "ok"], ["NO_CONTACT", "Sin contacto", "muted"],
  ["MANUAL", "Contacto manual", "muted"], ["SENT", "Enviadas", "ok"], ["REPLIED", "Respondieron", "ok"],
  ["CLOSED", "Cerradas", "muted"], ["DISCARDED", "Descartadas", "bad"], ["NEW", "Nuevas", "muted"],
];
export const STAGE_ONE: Record<string, string> = {
  PENDING: "Por aprobar", READY: "Lista", NO_CONTACT: "Sin contacto", MANUAL: "Contacto manual", SENT: "Enviada",
  REPLIED: "Respondió", CLOSED: "Cerrada", DISCARDED: "Descartada", NEW: "Nueva",
};
export const STAGE_TONE: Record<string, Tone> = Object.fromEntries(STAGES.map(([k, , t]) => [k, t]));

export const CATEGORY: Record<string, string> = {
  SOFTWARE_SAAS: "Software / SaaS", TECH_CONSULTING: "Consultoría tecnológica", INTERNAL_IT_DEPT: "Departamento de IT interno",
  CLOUD_INFRA_MSP: "Cloud / sistemas", AI_DATA_PRODUCT: "IA / datos / producto", INDUSTRY_WITH_IT: "Industria con IT",
  LARGE_WITH_TECH: "Gran empresa con tecnología", IT_RETAIL_REPAIR: "Tienda / reparación", RECRUITMENT_AGENCY: "Agencia de selección",
  NOT_TECH: "No tecnológica", UNCLEAR: "Sin clasificar",
};

export const REPLY: Record<string, [string, Tone]> = {
  INTERVIEW_REQUEST: ["entrevista", "ok"], POSITIVE_REPLY: ["respuesta positiva", "ok"], INFO_REQUEST: ["piden información", "accent"],
  REJECTION: ["no", "bad"], OBJECTION: ["no contactar", "bad"], AUTO_REPLY: ["respuesta automática", "muted"],
  BOUNCE: ["rebote", "bad"], OTHER: ["otro", "muted"],
};
