"use client";
import { useEffect, useState } from "react";
import { Cv } from "@/components/ajustes/Cv";
import { Envio } from "@/components/ajustes/Envio";
import { Perfil } from "@/components/ajustes/Perfil";
import { Actividad, Servicios } from "@/components/ajustes/Servicios";
import { Page } from "@/components/ui";

const TABS: [string, string][] = [["envio", "Envío y zonas"], ["perfil", "Perfil"], ["cv", "CV"], ["servicios", "Gmail y servicios"], ["actividad", "Actividad"]];

export default function Ajustes() {
  const [tab, setTab] = useState("envio");
  useEffect(() => {
    const h = window.location.hash.slice(1);
    if (TABS.some(([k]) => k === h)) setTab(h);
  }, []);
  function choose(t: string) { setTab(t); history.replaceState(null, "", `#${t}`); }
  return (
    <Page title="Ajustes" sub="Los cambios se aplican al momento y quedan en el registro de actividad.">
      <div className="flex gap-1">
        {TABS.map(([k, label]) => (
          <button key={k} onClick={() => choose(k)} className={`rounded px-2 py-1 text-xs ${k === tab ? "bg-white/[0.08] text-text" : "text-muted hover:text-text"}`}>{label}</button>
        ))}
      </div>
      {tab === "envio" && <Envio />}
      {tab === "perfil" && <Perfil />}
      {tab === "cv" && <Cv />}
      {tab === "servicios" && <Servicios />}
      {tab === "actividad" && <Actividad />}
    </Page>
  );
}
