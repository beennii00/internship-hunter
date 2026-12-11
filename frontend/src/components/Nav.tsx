"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useApi } from "@/lib/useApi";

type Home = { to_approve: number; inbox_to_approve: number };

const LINKS = [
  ["/", "Inicio"], ["/empresas", "Empresas"], ["/anadir", "Añadir empresas"], ["/bandeja", "Bandeja"], ["/ajustes", "Ajustes"],
] as const;

export function Nav() {
  const path = usePathname();
  const home = useApi<Home>("/api/home");
  const health = useApi<{ status: string }>("/api/health");
  const badge: Record<string, number> = { "/empresas": home.data?.to_approve ?? 0, "/bandeja": home.data?.inbox_to_approve ?? 0 };
  return (
    <nav className="sticky top-0 flex h-screen w-48 shrink-0 flex-col gap-0.5 border-r border-line px-3 py-4">
      <div className="mb-4 px-2">
        <div className="font-mono text-xs text-accent">internship/hunter</div>
        <div className="mt-1 flex items-center gap-1.5 text-[11px] text-muted">
          <span className={`h-1.5 w-1.5 rounded-full ${health.data?.status === "ok" ? "bg-ok" : "bg-bad"}`} />
          {health.data ? (health.data.status === "ok" ? "funcionando" : "con problemas") : health.error ? "servidor apagado" : "…"}
        </div>
      </div>
      {LINKS.map(([href, label]) => {
        const active = href === "/" ? path === "/" : path.startsWith(href);
        return (
          <Link key={href} href={href}
            className={`flex justify-between rounded px-2 py-1 ${active ? "bg-white/[0.06] text-text" : "text-muted hover:text-text"}`}>
            {label}
            {badge[href] > 0 && <span className="font-mono text-accent">{badge[href]}</span>}
          </Link>
        );
      })}
    </nav>
  );
}
