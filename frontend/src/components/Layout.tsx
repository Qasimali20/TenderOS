import { useQuery } from "@tanstack/react-query";
import clsx from "clsx";
import {
  BadgeCheck, BarChart3, Building2, ChevronDown, FileText, LayoutDashboard, LogOut, Menu, PenLine, Scale, ScrollText, Search, ServerCog, Workflow,
  type LucideIcon,
} from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { Link, NavLink, useLocation } from "react-router-dom";

import { api } from "@/api/client";
import { useSession } from "@/app/session";
import { DemoGuide } from "@/components/DemoGuide";
import { Brand } from "@/components/Brand";
import { ROLE_LABEL } from "@/lib/format";
import type { Health, OrgType } from "@/types";

interface Item { to: string; label: string; icon: LucideIcon; end?: boolean }
interface Group { title: string; items: Item[] }

const OVERSIGHT: Group = { title: "Oversight", items: [
  { to: "/app/agents", label: "Agent Control Center", icon: Workflow },
  { to: "/app/audit", label: "Audit & Approvals", icon: ScrollText },
] };
const ORGANISATION: Group = { title: "Organisation", items: [
  { to: "/app/organisation", label: "Company & Team", icon: Building2 },
  { to: "/app/system", label: "System Status", icon: ServerCog },
] };
const HOME: Item = { to: "/app", label: "Overview", icon: LayoutDashboard, end: true };

const NAV: Record<OrgType, Group[]> = {
  supplier: [
    { title: "Workspace", items: [HOME] },
    { title: "Opportunities", items: [
      { to: "/app/discovery", label: "Tender Discovery", icon: Search },
      { to: "/app/insights", label: "Market Intelligence", icon: BarChart3 },
      { to: "/app/workbench", label: "Tender Workbench", icon: FileText },
    ] },
    { title: "Bidding", items: [{ to: "/app/bid-studio", label: "Bid Studio", icon: PenLine }] },
    OVERSIGHT, ORGANISATION,
  ],
  authority: [
    { title: "Workspace", items: [HOME] },
    { title: "Tenders", items: [
      { to: "/app/discovery", label: "Our Tenders", icon: Search },
      { to: "/app/insights", label: "Portfolio Insights", icon: BarChart3 },
      { to: "/app/workbench", label: "Tender Workbench", icon: FileText },
    ] },
    { title: "Evaluation", items: [{ to: "/app/evaluation", label: "Evaluation Room", icon: Scale }] },
    OVERSIGHT, ORGANISATION,
  ],
  platform: [
    { title: "Workspace", items: [HOME] },
    { title: "Tenders", items: [
      { to: "/app/discovery", label: "All Tenders", icon: Search },
      { to: "/app/insights", label: "Market Intelligence", icon: BarChart3 },
      { to: "/app/workbench", label: "Tender Workbench", icon: FileText },
    ] },
    { title: "Platform", items: [{ to: "/app/organisations", label: "Organisations", icon: BadgeCheck }] },
    OVERSIGHT, ORGANISATION,
  ],
};

const WORKSPACE: Record<OrgType, string> = { supplier: "Supplier workspace", authority: "Procuring authority", platform: "Platform administration" };

function UserMenu() {
  const { me, signOut } = useSession();
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent) => !ref.current?.contains(e.target as Node) && setOpen(false);
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, [open]);
  return (
    <div ref={ref} className="relative">
      <button type="button" onClick={() => setOpen((v) => !v)} aria-haspopup="menu" aria-expanded={open}
        className="flex items-center gap-2 rounded-md border border-line bg-white px-2.5 py-1.5 text-left hover:bg-slate-50">
        <span className="grid h-7 w-7 place-items-center rounded-full bg-brand-500 text-xs font-semibold uppercase text-white">
          {me.name.split(/\s+/).slice(0, 2).map((p) => p[0]).join("")}
        </span>
        <span className="hidden leading-tight sm:block">
          <span className="block text-[13px] font-medium">{me.name}</span>
          <span className="block text-[11px] text-ink-faint">{ROLE_LABEL[me.role] ?? me.role}</span>
        </span>
        <ChevronDown className="h-4 w-4 text-ink-faint" />
      </button>
      {open && (
        <div role="menu" className="card absolute right-0 z-40 mt-1.5 w-64 overflow-hidden shadow-lg">
          <div className="border-b border-line px-3 py-2.5">
            <div className="truncate font-medium">{me.name}</div>
            <div className="truncate text-xs text-ink-faint">{me.email}</div>
          </div>
          <Link to="/app/organisation" role="menuitem" onClick={() => setOpen(false)} className="flex items-center gap-2 px-3 py-2 hover:bg-slate-50">
            <Building2 className="h-4 w-4 text-ink-faint" /> Company, team and password
          </Link>
          <button type="button" role="menuitem" onClick={signOut} className="flex w-full items-center gap-2 border-t border-line px-3 py-2 text-left hover:bg-slate-50">
            <LogOut className="h-4 w-4 text-ink-faint" /> Sign out
          </button>
        </div>
      )}
    </div>
  );
}

export function Layout({ children }: { children: ReactNode }) {
  const { me } = useSession();
  const health = useQuery({ queryKey: ["health"], queryFn: () => api.get<Health>("/health"), refetchInterval: 60_000 });
  const live = health.data?.effective_inference === "live" && health.data.models.llm?.status === "ok";
  // Below the `lg` breakpoint the navigation is a drawer, so the page keeps the full width of a phone or tablet.
  const [navOpen, setNavOpen] = useState(false);
  const { pathname } = useLocation();
  useEffect(() => setNavOpen(false), [pathname]);

  return (
    <div className="flex h-screen overflow-hidden">
      {navOpen && <button type="button" aria-label="Close menu" onClick={() => setNavOpen(false)} className="fixed inset-0 z-40 bg-slate-900/50 lg:hidden" />}
      <nav aria-label="Main" className={clsx("grid-lines fixed inset-y-0 left-0 z-50 flex w-[248px] shrink-0 flex-col bg-brand-900 text-brand-100 transition-transform duration-200 lg:static lg:translate-x-0",
        navOpen ? "translate-x-0 shadow-2xl" : "-translate-x-full")}>
        <Link to="/app" className="flex h-16 items-center px-5"><Brand tone="light" /></Link>
        <div className="flex-1 overflow-y-auto px-3 pb-3 scroll-thin">
          {NAV[me.organization_type].map((group) => (
            <div key={group.title} className="mt-6 first:mt-2">
              <div className="px-3 pb-1.5 text-[10.5px] font-semibold uppercase tracking-[0.12em] text-brand-100/40">{group.title}</div>
              <ul className="space-y-0.5">
                {group.items.map(({ to, label, icon: Icon, end }) => (
                  <li key={to}>
                    <NavLink to={to} end={end}
                      className={({ isActive }) => clsx("flex items-center gap-3 rounded-lg px-3 py-2 text-[13.5px] transition-colors",
                        isActive ? "bg-white font-semibold text-brand-900 shadow-sm" : "text-brand-100/85 hover:bg-white/10 hover:text-white")}>
                      <Icon className="h-4 w-4 shrink-0" />{label}
                    </NavLink>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
        <div className="border-t border-white/10 bg-brand-900 px-5 py-4 text-[12px] leading-5 text-brand-100/60">
          Agents prepare and check. People approve and decide.
        </div>
      </nav>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-16 shrink-0 items-center gap-3 border-b border-line bg-white px-4 lg:px-8">
          <button type="button" onClick={() => setNavOpen(true)} aria-label="Open menu" aria-expanded={navOpen}
            className="-ml-1 grid h-9 w-9 shrink-0 place-items-center rounded-md border border-line text-ink-soft hover:bg-slate-50 lg:hidden">
            <Menu className="h-5 w-5" />
          </button>
          <div className="min-w-0 flex-1 leading-tight">
            <div className="truncate font-semibold">{me.organization_name}</div>
            <div className="truncate text-[11px] text-ink-faint">{WORKSPACE[me.organization_type]}</div>
          </div>
          <div className="flex shrink-0 items-center gap-3">
            {!me.organization_verified && me.organization_type !== "platform" && (
              <Link to="/app/organisation?tab=verification" className="hidden items-center gap-1.5 rounded-full bg-amber-50 px-2.5 py-1 text-xs font-medium text-amber-800 ring-1 ring-inset ring-amber-600/25 md:inline-flex">
                <span className="h-1.5 w-1.5 rounded-full bg-amber-500" />Organisation not verified
              </Link>
            )}
            {health.data && !live && (
              <Link to="/app/system" className="hidden items-center gap-1.5 rounded-full bg-amber-50 px-2.5 py-1 text-xs font-medium text-amber-800 ring-1 ring-inset ring-amber-600/25 md:inline-flex">
                <span className="h-1.5 w-1.5 rounded-full bg-amber-500" />Model service unavailable
              </Link>
            )}
            <UserMenu />
          </div>
        </header>
        <main className="min-h-0 flex-1 overflow-y-auto scroll-thin"><div className="mx-auto max-w-[1560px] px-4 py-5 lg:px-8 lg:py-7">{children}</div></main>
        <DemoGuide />
      </div>
    </div>
  );
}
