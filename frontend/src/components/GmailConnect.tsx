"use client";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { Btn } from "./ui";

type Status = { connected: boolean; ok: boolean; connecting: boolean; account: string | null };

/** Opens Google's permission page; waits until Gmail works again, then calls onDone. */
export function ReconnectGmail({ onDone, label = "Reconectar Gmail" }: { onDone?: () => void; label?: string }) {
  const [msg, setMsg] = useState<string | null>(null);
  const [waiting, setWaiting] = useState(false);

  useEffect(() => {
    if (!waiting) return;
    const t = setInterval(async () => {
      try {
        const s = await api<Status>("/api/gmail/status");
        if (s.connected && s.ok && !s.connecting) { setWaiting(false); setMsg(`Conectado como ${s.account}. Los envíos se reanudan solos.`); onDone?.(); }
        else if (!s.connecting) { setWaiting(false); setMsg("No se completó. Vuelve a intentarlo (mira Ajustes → Actividad si falla)."); }
      } catch { /* backend restarting: keep waiting */ }
    }, 3000);
    return () => clearInterval(t);
  }, [waiting, onDone]);

  async function start() {
    try {
      await api("/api/gmail/connect", { method: "POST" });
      setWaiting(true);
      setMsg("Se ha abierto una ventana de Google en tu navegador: elige tu cuenta y pulsa «Continuar» y «Permitir».");
    } catch (e) { setMsg((e as Error).message); }
  }
  return (
    <span className="inline-flex flex-wrap items-center gap-2">
      <Btn kind="primary" onClick={start} disabled={waiting}>{waiting ? "Esperando a Google…" : label}</Btn>
      {msg && <span className="text-xs text-muted">{msg}</span>}
    </span>
  );
}
