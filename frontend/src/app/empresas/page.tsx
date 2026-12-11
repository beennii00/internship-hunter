"use client";
import { useEffect, useState } from "react";
import { ApprovalCard, type Approval } from "@/components/ApprovalCard";
import { Btn, CATEGORY, ErrorLine, H, Page, Panel, REPLY, STAGES, STAGE_ONE, STAGE_TONE, Table, Tag, fmt, score } from "@/components/ui";
import { API, api } from "@/lib/api";
import { useApi } from "@/lib/useApi";

type Row = {
  id: number; name: string; website: string | null; location: string | null; stage: string; stage_reason: string | null;
  favorite: boolean; fit_score: number | null; category: string | null; email: string | null; contact_form: string | null;
  approval: { id: number; status: string; not_before: string | null; subject: string | null } | null; sent_at: string | null;
  sent_via: "EMAIL" | "FORM" | "LINKEDIN" | "OTHER" | null;
};
type Detail = {
  id: number; name: string; website: string | null; location: string | null; stage: string; stage_reason: string | null;
  feedback: string | null; is_seed: boolean | null; category: string | null; fit_score: number | null; careers_url: string | null;
  discovery_source: string | null; best_email: string | null;
  verification: { status?: string; activity?: string; contact_form?: string | null; evidence?: Record<string, string>;
    fit_breakdown?: string[]; opportunity_breakdown?: string[]; sources?: string[] } | null;
  jobs: { id: number; title: string; status: string; url: string; location: string | null; discovered_at: string }[];
  contacts: { id: number; full_name: string; email: string | null; email_status: string; source_url: string | null; do_not_contact: boolean }[];
  applications: { id: number; channel: string; status: string; applied_at: string | null; draft: Record<string, string>; outcome: string | null }[];
  approvals: Approval[];
  messages: { id: number; direction: string; from_addr: string | null; to_addr: string | null; subject: string | null; body_text: string | null;
    sent_at: string | null; classification: string | null }[];
};

const EVIDENCE: Record<string, string> = {
  activity_evidence: "a qué se dedica", valencia_evidence: "Valencia", remote_evidence: "remoto",
  internal_it_evidence: "equipo de IT", hiring_evidence: "contratación", tech_evidence: "tecnología",
};

export default function Empresas() {
  const [tab, setTab] = useState("PENDING");
  const [q, setQ] = useState("");
  const home = useApi<{ stages: Record<string, number> }>("/api/home");
  const list = useApi<Row[]>(`/api/pipeline?stage=${tab}${q ? `&q=${encodeURIComponent(q)}` : ""}`);
  const [openId, setOpenId] = useState<number | null>(null);

  useEffect(() => {
    const h = window.location.hash.slice(1);
    if (STAGES.some(([k]) => k === h)) setTab(h);
  }, []);
  function choose(t: string) { setTab(t); setOpenId(null); history.replaceState(null, "", `#${t}`); }
  function changed() { list.reload(); home.reload(); }
  const pending = tab === "PENDING" ? (list.data ?? []).filter((r) => r.approval?.status === "PENDING") : [];
  const [bulk, setBulk] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  async function approveAll() {
    if (!confirm(`¿Aprobar los ${pending.length} correos que ves? Saldrán poco a poco, `
      + "respetando el límite diario y la separación entre envíos (y esperarán si Gmail está desconectado).")) return;
    setBusy(true);
    let ok = 0;
    const failed: string[] = [];
    for (const r of pending) {  // defer: approved now, the app sends them within the limits
      try { await api(`/api/approvals/${r.approval!.id}/approve`, { method: "POST", body: JSON.stringify({ defer: true }) }); ok++; }
      catch (e) {
        const m = (e as Error).message;
        if (m.includes("pausa")) { failed.push(m); break; }  // same answer for all of them: stop asking
        failed.push(`${r.name} (${m})`);
      }
    }
    setBusy(false);
    setBulk([ok ? `${ok} aprobado${ok === 1 ? "" : "s"}: saldrán poco a poco, dentro de los límites de envío.` : "",
      failed.length ? `No se pudo: ${failed.join("; ")}` : ""].filter(Boolean).join(" "));
    changed();
  }

  return (
    <Page title="Empresas" sub="Cada empresa está en un solo estado. Las ★ favoritas van siempre primero."
      actions={<a className="rounded border border-line px-2.5 py-1 text-xs hover:border-muted" href={`${API}/api/companies/export.csv`}>Exportar CSV</a>}>
      <div className="flex flex-wrap items-center gap-1">
        {STAGES.map(([k, label]) => (
          <button key={k} onClick={() => choose(k)}
            className={`rounded px-2 py-1 text-xs ${k === tab ? "bg-white/[0.08] text-text" : "text-muted hover:text-text"}`}>
            {label} <span className="font-mono">{home.data?.stages[k] ?? ""}</span>
          </button>
        ))}
        <span className="ml-auto" />
        {pending.length > 0 && <Btn kind="primary" onClick={approveAll} disabled={busy}>
          {busy ? "Aprobando…" : `Aprobar todo (${pending.length})`}</Btn>}
        <input className="!w-56" placeholder="Buscar por nombre o ciudad…" value={q} onChange={(e) => setQ(e.target.value)} />
      </div>
      {bulk && <p className="text-xs text-muted">{bulk}</p>}
      <ErrorLine error={list.error} />
      <div className={`grid gap-4 ${openId ? "xl:grid-cols-[minmax(0,1fr)_560px]" : ""}`}>
        <Panel>
          <Table rows={list.data} empty="No hay empresas en este estado." onRow={(r) => setOpenId(r.id)} selected={(r) => r.id === openId} cols={[
            { key: "fav", label: "", render: (r) => <span className={r.favorite ? "text-accent" : "text-line"}>★</span> },
            { key: "name", label: "Empresa", render: (r) => <span className="font-medium">{r.name}</span> },
            { key: "why", label: "Motivo", render: (r) => <span className="text-muted">{r.stage_reason ?? "—"}</span> },
            { key: "detail", label: tab === "PENDING" ? "Correo" : tab === "SENT" ? "Enviado" : "Contacto", render: (r) =>
              tab === "PENDING" && r.approval ? <span>{r.approval.subject}</span>
                : r.sent_at ? <span className="flex flex-wrap items-center gap-1.5">
                    <span className="font-mono text-muted">{fmt(r.sent_at)}</span>
                    {r.sent_via === "EMAIL" ? <Tag>correo</Tag> : <Tag tone="accent">{r.sent_via === "OTHER" ? "por otra vía" : `a mano · ${r.sent_via === "LINKEDIN" ? "LinkedIn" : "formulario"}`}</Tag>}
                  </span>
                : <span className="font-mono text-muted">{r.email ?? (r.contact_form ? "formulario" : "—")}</span> },
            { key: "fit", label: "Encaje", render: (r) => score(r.fit_score) },
            { key: "location", label: "Ubicación", render: (r) => <span className="text-muted">{r.location ?? "—"}</span> },
          ]} />
        </Panel>
        {openId && <Ficha key={openId} id={openId} onClose={() => setOpenId(null)} onChange={changed} />}
      </div>
    </Page>
  );
}

function Ficha({ id, onClose, onChange }: { id: number; onClose: () => void; onChange: () => void }) {
  const { data: c, error, reload } = useApi<Detail>(`/api/pipeline/${id}`);
  const [note, setNote] = useState<string | null>(null);
  const refresh = () => { reload(); onChange(); };
  async function post(path: string, body?: object, done?: string) {
    try { await api(path, { method: "POST", body: body ? JSON.stringify(body) : undefined }); if (done) setNote(done); refresh(); }
    catch (e) { setNote((e as Error).message); }
  }
  if (!c) return <Panel><ErrorLine error={error} />{!error && <p className="text-muted">Cargando…</p>}</Panel>;
  const v = c.verification ?? {};
  const open = c.approvals.filter((a) => a.status === "PENDING" || a.status === "APPROVED");
  const evidence = Object.entries(v.evidence ?? {}).filter(([, x]) => x);
  const manualOk = ["READY", "NO_CONTACT", "MANUAL"].includes(c.stage);

  return (
    <Panel title={c.name} right={<button className="text-xs text-muted hover:text-text" onClick={onClose}>cerrar</button>}>
      <div className="flex flex-wrap items-center gap-2">
        <Tag tone={STAGE_TONE[c.stage]}>{STAGE_ONE[c.stage] ?? c.stage}</Tag>
        <span className="text-muted">{c.stage_reason}</span>
      </div>
      <div className="mt-2 flex flex-wrap gap-2">
        <Btn onClick={() => post(`/api/companies/${c.id}/feedback`, { feedback: c.feedback === "FAVORITE" ? null : "FAVORITE" })}>
          {c.feedback === "FAVORITE" ? "★ Favorita" : "☆ Marcar favorita"}</Btn>
        {c.feedback === "IRRELEVANT"
          ? <Btn onClick={() => post(`/api/companies/${c.id}/feedback`, { feedback: null })}>Recuperar</Btn>
          : <Btn kind="danger" onClick={() => post(`/api/companies/${c.id}/feedback`, { feedback: "IRRELEVANT" })}>Descartar</Btn>}
        <Btn onClick={() => post(`/api/companies/${c.id}/verify`, undefined, "Leyendo su web… vuelve a abrir la ficha en un minuto.")}>Volver a verificar</Btn>
        {c.stage === "READY" && <Btn kind="primary" onClick={() => post(`/api/companies/${c.id}/prepare`, undefined,
          "Redactando el correo… aparecerá en «Por aprobar» en menos de un minuto.")}>Redactar correo ahora</Btn>}
      </div>
      {manualOk && <AlreadyContacted cid={c.id} onDone={refresh} />}
      {note && <p className="mt-2 text-xs text-muted">{note}</p>}
      <p className="mt-2 text-muted">
        {c.website ? <a className="text-text underline" href={c.website} target="_blank" rel="noreferrer">{c.website}</a> : "sin web"}
        {" · "}{c.location ?? "ubicación desconocida"}{c.category && ` · ${CATEGORY[c.category] ?? c.category}`}
      </p>
      <Website cid={c.id} current={c.website} onDone={(msg) => { setNote(msg); refresh(); }} />

      {open.length > 0 && (<><H>Mensaje</H>{open.map((a) => <ApprovalCard key={a.id} a={a} onDone={refresh} />)}</>)}
      {!open.length && c.applications.filter((a) => a.channel === "EMAIL" && a.status === "READY").map((a) => (
        <div key={a.id}>
          <H>Mensaje redactado</H>
          <p className="font-medium">{a.draft.subject}</p>
          <pre className="whitespace-pre-wrap font-sans text-muted">{a.draft.body}</pre>
          <div className="mt-2"><Btn kind="primary" onClick={() => post(`/api/applications/${a.id}/submit`)}>Pasarlo a aprobación</Btn></div>
        </div>
      ))}

      <H>Contacto</H>
      {c.contacts.filter((x) => x.email).length ? c.contacts.filter((x) => x.email).map((x) => (
        <p key={x.id} className="flex flex-wrap items-center gap-1.5">
          <span className={`font-mono ${x.email === c.best_email ? "text-text" : "text-muted"}`}>{x.email}</span>
          {x.email === c.best_email && <Tag tone="ok">se usa este</Tag>}
          {x.do_not_contact && <Tag tone="bad">no contactar</Tag>}
          {x.source_url && <a className="text-[11px] text-muted underline" href={x.source_url} target="_blank" rel="noreferrer">dónde aparece</a>}
        </p>
      )) : <p className="text-muted">No hay ningún correo público.</p>}
      {v.contact_form && <p>Formulario: <a className="underline" href={v.contact_form} target="_blank" rel="noreferrer">{v.contact_form}</a></p>}
      {c.careers_url && <p>Empleo: <a className="underline" href={c.careers_url} target="_blank" rel="noreferrer">{c.careers_url}</a></p>}
      <AddEmail cid={c.id} onDone={refresh} />

      {manualOk && <Manual cid={c.id} onDone={refresh} />}

      <H>Qué hace</H>
      <p>{v.activity ?? <span className="text-muted">Aún no se ha leído su web.</span>}</p>
      {evidence.length > 0 && (
        <ul className="mt-1 flex flex-col gap-0.5 text-muted">
          {evidence.map(([k, x]) => <li key={k}><span>{EVIDENCE[k] ?? k}:</span> <span className="text-text">“{x}”</span></li>)}
        </ul>
      )}

      <H>Por qué encaja · {score(c.fit_score)}</H>
      <ul className="list-disc pl-4 text-muted">{(v.fit_breakdown ?? ["sin puntuar todavía"]).map((x) => <li key={x}>{x}</li>)}</ul>

      <H>Señales de que contrata</H>
      {c.jobs.length ? c.jobs.map((j) => (
        <p key={j.id}>{j.url.startsWith("http") ? <a className="hover:underline" href={j.url} target="_blank" rel="noreferrer">{j.title}</a> : j.title}
          <span className="text-muted"> · {j.location ?? ""} · {fmt(j.discovered_at)}</span></p>
      )) : <p className="text-muted">Ningún anuncio conocido (el correo es una candidatura espontánea).</p>}
      {(v.opportunity_breakdown ?? []).length > 0 && <ul className="mt-1 list-disc pl-4 text-muted">{v.opportunity_breakdown!.map((x) => <li key={x}>{x}</li>)}</ul>}

      <H>Historial</H>
      {!c.applications.length && !c.messages.length && <p className="text-muted">Todavía no le has escrito.</p>}
      {c.applications.filter((a) => a.channel === "MANUAL").map((a) => (
        <p key={a.id}><Tag>{a.draft.channel === "OTHER" ? "por otra vía (portal, bolsa de empleo…)" : `a mano · ${a.draft.channel === "FORM" ? "formulario" : "LinkedIn"}`}</Tag> <span className="font-mono text-muted">{fmt(a.applied_at)}</span></p>
      ))}
      {c.messages.map((m) => (
        <details key={m.id} className="border-b border-line/60 py-1">
          <summary className="cursor-pointer">
            <Tag tone={m.direction === "IN" ? "ok" : "muted"}>{m.direction === "IN" ? "recibido" : "enviado"}</Tag>{" "}
            {m.classification && REPLY[m.classification] && <><Tag tone={REPLY[m.classification][1]}>{REPLY[m.classification][0]}</Tag>{" "}</>}
            {m.subject} <span className="font-mono text-muted">{fmt(m.sent_at)}</span>
          </summary>
          <pre className="mt-1 whitespace-pre-wrap font-sans text-muted">{m.body_text}</pre>
        </details>
      ))}
      {c.approvals.filter((a) => a.status === "REJECTED").length > 0 && (
        <p className="mt-1 text-muted">{c.approvals.filter((a) => a.status === "REJECTED").length} borrador(es) rechazado(s) por ti.</p>
      )}
      <p className="mt-3 text-[11px] text-muted">Encontrada vía {c.discovery_source ?? "—"}{(v.sources?.length ?? 0) > 0 && ` · páginas leídas: ${v.sources!.join(" · ")}`}</p>
    </Panel>
  );
}

function AlreadyContacted({ cid, onDone }: { cid: number; onDone: () => void }) {
  const [open, setOpen] = useState(false);
  const [channel, setChannel] = useState("OTHER");
  const [text, setText] = useState("");
  const [err, setErr] = useState<string | null>(null);
  async function save() {
    setErr(null);
    try { await api(`/api/companies/${cid}/manual-sent`, { method: "POST", body: JSON.stringify({ channel, text }) }); setOpen(false); onDone(); }
    catch (e) { setErr((e as Error).message); }
  }
  if (!open) return <div className="mt-2"><Btn onClick={() => setOpen(true)}>✓ Ya he contactado con ellos</Btn></div>;
  return (
    <div className="mt-2 flex flex-col gap-2 rounded border border-line p-2">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-muted">¿Cómo?</span>
        <select className="!w-64" value={channel} onChange={(e) => setChannel(e.target.value)}>
          <option value="OTHER">Otra vía (correo propio, portal de empleo, bolsa de la universidad, teléfono…)</option>
          <option value="FORM">Formulario de su web</option>
          <option value="LINKEDIN">LinkedIn</option>
        </select>
      </div>
      <input placeholder="Nota opcional (p. ej. «me inscribí en su oferta por la bolsa de empleo»)" value={text} onChange={(e) => setText(e.target.value)} />
      <div className="flex gap-2">
        <Btn kind="primary" onClick={save}>Guardar: pasa a «Enviadas»</Btn>
        <Btn onClick={() => setOpen(false)}>Cancelar</Btn>
      </div>
      <p className="text-[11px] text-muted">La app vigila sus respuestas en tu Gmail; si no responden en 14 días, pasa a «Cerrada».</p>
      <ErrorLine error={err} />
    </div>
  );
}

function Website({ cid, current, onDone }: { cid: number; current: string | null; onDone: (msg: string) => void }) {
  const [open, setOpen] = useState(false);
  const [site, setSite] = useState("");
  const [err, setErr] = useState<string | null>(null);
  async function save() {
    setErr(null);
    try {
      await api(`/api/companies/${cid}/website`, { method: "POST", body: JSON.stringify({ website: site }) });
      setOpen(false); setSite("");
      onDone("Web cambiada. Se descartan los correos y el borrador de la web anterior, y se lee la nueva (un minuto); vuelve a abrir la ficha.");
    } catch (e) { setErr((e as Error).message); }
  }
  if (!open) return <div className="mt-2"><Btn onClick={() => setOpen(true)}>{current ? "¿No es su web? Cambiarla" : "Añadir su web"}</Btn></div>;
  return (
    <div className="mt-1 flex flex-col gap-1">
      <div className="flex gap-2">
        <input autoFocus placeholder="https://su-web-de-verdad.com" value={site} onChange={(e) => setSite(e.target.value)} />
        <Btn kind="primary" onClick={save} disabled={site.trim().length < 4}>Guardar web</Btn>
        <Btn onClick={() => { setOpen(false); setErr(null); }}>Cancelar</Btn>
      </div>
      <ErrorLine error={err} />
    </div>
  );
}

function AddEmail({ cid, onDone }: { cid: number; onDone: () => void }) {
  const [email, setEmail] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const v = email.trim();
  const isSite = !v.includes("@") && /^(https?:\/\/)?[\w-]+(\.[\w-]+)+(\/\S*)?$/i.test(v);  // a website, not an email
  async function add() {
    setErr(null); setMsg(null);
    try {
      if (isSite) {
        await api(`/api/companies/${cid}/website`, { method: "POST", body: JSON.stringify({ website: v }) });
        setMsg("Web cambiada: se descarta lo de la web anterior y se lee la nueva (un minuto). Vuelve a abrir la ficha.");
      } else {
        await api(`/api/companies/${cid}/contacts`, { method: "POST", body: JSON.stringify({ email: v }) });
      }
      setEmail(""); onDone();
    } catch (e) { setErr((e as Error).message); }
  }
  return (
    <div className="mt-2 flex flex-col gap-1">
      <div className="flex gap-2">
        <input placeholder="Pega aquí su correo (rrhh@empresa.com) o su web de verdad (https://empresa.com)" value={email} onChange={(e) => setEmail(e.target.value)} />
        <Btn kind={isSite ? "primary" : "default"} onClick={add} disabled={!v.includes("@") && !isSite}>{isSite ? "Cambiar web" : "Añadir correo"}</Btn>
      </div>
      {msg && <p className="text-xs text-ok">{msg}</p>}
      <ErrorLine error={err} />
    </div>
  );
}

function Manual({ cid, onDone }: { cid: number; onDone: () => void }) {
  const [channel, setChannel] = useState("FORM");
  const [max, setMax] = useState(750);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  async function generate() {
    setBusy(true); setErr(null);
    try { setText((await api<{ text: string }>(`/api/companies/${cid}/manual-message`, { method: "POST", body: JSON.stringify({ channel, max_chars: max }) })).text); }
    catch (e) { setErr((e as Error).message); }
    setBusy(false);
  }
  async function sent() {
    try { await api(`/api/companies/${cid}/manual-sent`, { method: "POST", body: JSON.stringify({ channel, text }) }); onDone(); }
    catch (e) { setErr((e as Error).message); }
  }
  return (
    <>
      <H>Escribirles a mano (formulario o LinkedIn)</H>
      <div className="flex flex-wrap items-center gap-2">
        <select className="!w-40" value={channel} onChange={(e) => setChannel(e.target.value)}>
          <option value="FORM">Formulario de su web</option><option value="LINKEDIN">Mensaje de LinkedIn</option>
        </select>
        <label className="flex items-center gap-1 text-muted">máx.
          <input className="!w-20" type="number" min={200} max={3000} value={max} onChange={(e) => setMax(+e.target.value)} /> caracteres</label>
        <Btn onClick={generate} disabled={busy}>{busy ? "Escribiendo…" : text ? "Generar otro" : "Generar texto"}</Btn>
      </div>
      {text && (<>
        <textarea className="mt-2" rows={8} value={text} onChange={(e) => setText(e.target.value)} />
        <div className="mt-1 flex items-center gap-2">
          <span className={`font-mono text-[11px] ${text.length > max ? "text-bad" : "text-muted"}`}>{text.length} / {max}</span>
          <Btn onClick={() => { navigator.clipboard.writeText(text); setCopied(true); }}>{copied ? "Copiado" : "Copiar"}</Btn>
          <Btn kind="primary" onClick={sent}>Ya lo he enviado</Btn>
        </div>
      </>)}
      {!text && <p className="mt-1 text-[11px] text-muted">Sin «adjunto mi CV» (en un formulario no se puede); remite a tu web y ofrece enviarlo por correo.</p>}
      <ErrorLine error={err} />
    </>
  );
}
