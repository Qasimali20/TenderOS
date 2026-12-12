import clsx from "clsx";
import { ArrowRight, Bot, Check, Cog, Lock, Play, UserCheck } from "lucide-react";
import { useState, type CSSProperties, type ReactNode } from "react";
import { Link } from "react-router-dom";

import { useAuth } from "@/app/session";
import { Brand } from "@/components/Brand";
import { DemoLauncher, useDemoInfo } from "@/components/DemoLauncher";

const BUTTON = "inline-flex h-11 items-center justify-center gap-2 rounded-lg px-5 text-[14px] font-semibold transition-colors";
const GRID: CSSProperties = {
  backgroundImage: "linear-gradient(rgba(255,255,255,.07) 1px, transparent 1px), linear-gradient(90deg, rgba(255,255,255,.07) 1px, transparent 1px)",
  backgroundSize: "48px 48px",
};
const Accent = ({ children, light }: { children: ReactNode; light?: boolean }) => (
  <em className={clsx("font-display font-normal italic tracking-normal", light ? "text-brand-500" : "text-[#8fb4ff]")}>{children}</em>
);

function Heading({ children, sub, dark }: { children: ReactNode; sub?: string; dark?: boolean }) {
  return (
    <div className="max-w-2xl">
      <h2 className={clsx("text-[34px] font-semibold leading-[1.1] tracking-tight sm:text-[40px]", dark ? "text-white" : "text-ink")}>{children}</h2>
      {sub && <p className={clsx("mt-3 text-[16px] leading-7", dark ? "text-brand-100/80" : "text-ink-soft")}>{sub}</p>}
    </div>
  );
}

function Tile({ title, text, className, children }: { title: string; text: string; className?: string; children: ReactNode }) {
  return (
    <div className={clsx("flex flex-col justify-between rounded-2xl border border-line bg-white p-6", className)}>
      <div className="mb-6 flex min-h-[104px] items-center">{children}</div>
      <div><div className="text-[16px] font-semibold text-ink">{title}</div><p className="mt-1 text-[14px] leading-6 text-ink-soft">{text}</p></div>
    </div>
  );
}

const Chip = ({ tone, children }: { tone: "green" | "amber" | "red" | "slate" | "blue"; children: ReactNode }) => (
  <span className={clsx("rounded-md px-2 py-1 text-[12px] font-medium ring-1 ring-inset", {
    green: "bg-emerald-50 text-emerald-800 ring-emerald-600/20", amber: "bg-amber-50 text-amber-800 ring-amber-600/25",
    red: "bg-rose-50 text-rose-800 ring-rose-600/20", slate: "bg-slate-100 text-slate-700 ring-slate-500/20", blue: "bg-brand-50 text-brand-700 ring-brand-500/20",
  }[tone])}>{children}</span>
);

/** The path of one real requirement: page, register, rule, status. */
function Trace() {
  const steps: [string, ReactNode][] = [
    ["Page 33", <p key="q" className="font-display text-[19px] leading-7 text-ink">“…shall carry a minimum warranty of one (01) year from the date of delivery/installation.”</p>],
    ["Register", <div key="r" className="space-y-2"><div className="font-mono text-[13px] font-semibold">REQ-020</div><div className="flex flex-wrap gap-1.5"><Chip tone="blue">Mandatory</Chip><Chip tone="green">Citation verified</Chip></div></div>],
    ["Rule", <pre key="c" className="font-mono text-[12.5px] leading-6 text-ink">{"warranty ≥ 1 year\nissued to you\nnot expired"}</pre>],
    ["Your status", <div key="s" className="flex flex-col items-start gap-1.5"><Chip tone="green">Compliant</Chip><Chip tone="amber">Partially compliant</Chip><Chip tone="red">Missing</Chip></div>],
  ];
  return (
    <ol className="grid gap-px overflow-hidden rounded-2xl border border-line bg-line md:grid-cols-[1.5fr_1fr_1fr_1fr]">
      {steps.map(([label, body], index) => (
        <li key={label} className="relative bg-white p-6">
          <div className="mb-4 flex items-center gap-2 text-[12px] font-semibold uppercase tracking-wider text-ink-faint">
            <span className="grid h-5 w-5 place-items-center rounded-full bg-brand-500 text-[11px] text-white">{index + 1}</span>{label}
          </div>
          {body}
        </li>
      ))}
    </ol>
  );
}

const ROLES: { icon: typeof Bot; name: string; line: string; tasks: string[]; color: string }[] = [
  { icon: Bot, name: "Models", line: "read and draft", color: "text-violet-300", tasks: ["Extract requirements", "Read evidence", "Draft responses", "Challenge claims"] },
  { icon: Cog, name: "Code", line: "checks and calculates", color: "text-[#8fb4ff]", tasks: ["Verify citations", "Dates and legal names", "Eligibility gates", "Scores and arithmetic"] },
  { icon: UserCheck, name: "People", line: "decide", color: "text-emerald-300", tasks: ["Approve requirements", "Approve amendments", "Open bids", "Sign off the report"] },
];

export default function Landing() {
  const { me } = useAuth();
  const primary = me ? { to: "/app", label: "Open your workspace" } : { to: "/register", label: "Get started" };
  const demo = useDemoInfo();
  const [launcher, setLauncher] = useState(() => new URLSearchParams(window.location.search).get("demo") === "1");
  const tryDemo = demo.data?.available ? (
    <button type="button" onClick={() => setLauncher(true)} className={`${BUTTON} bg-white text-brand-900 hover:bg-brand-50`}>
      <Play className="h-4 w-4 fill-current" />Try the demo
    </button>
  ) : null;
  return (
    <div className="bg-white text-ink">
      <div className="relative overflow-hidden bg-brand-900">
        <div aria-hidden="true" className="absolute inset-0" style={GRID} />
        <div aria-hidden="true" className="absolute inset-0 bg-[radial-gradient(60%_50%_at_75%_0%,rgba(36,86,200,.55),transparent)]" />
        <div aria-hidden="true" className="absolute inset-x-0 bottom-0 h-40 bg-gradient-to-b from-transparent to-brand-900" />

        <header className="relative mx-auto flex h-16 max-w-6xl items-center justify-between px-6">
          <Link to="/"><Brand tone="light" /></Link>
          <nav aria-label="Sections" className="hidden items-center gap-8 text-[14px] text-brand-100/80 md:flex">
            <a href="#how" className="hover:text-white">How it works</a>
            <a href="#product" className="hover:text-white">Product</a>
            <a href="#amendments" className="hover:text-white">Amendments</a>
            <a href="#control" className="hover:text-white">Control</a>
          </nav>
          <div className="flex items-center gap-1.5">
            {!me && <Link to="/login" className="rounded-lg px-3 py-2 text-[14px] font-medium text-white hover:bg-white/10">Sign in</Link>}
            <Link to={primary.to} className="rounded-lg bg-white px-3.5 py-2 text-[14px] font-semibold text-brand-900 hover:bg-brand-50">{me ? "Open workspace" : "Get started"}</Link>
          </div>
        </header>

        <section className="relative mx-auto max-w-6xl px-6 pt-16 text-center md:pt-24">
          <h1 className="mx-auto max-w-4xl text-[46px] font-semibold leading-[1.04] tracking-[-0.025em] text-white sm:text-[68px]">
            Know where you stand <Accent>before</Accent> you bid.
          </h1>
          <p className="mx-auto mt-6 max-w-xl text-[18px] leading-8 text-brand-100/85">
            Every tender requirement traced to its page, and checked against the documents you actually hold.
          </p>
          <div className="mt-8 flex flex-wrap justify-center gap-3">
            {tryDemo ?? <Link to={primary.to} className={`${BUTTON} bg-white text-brand-900 hover:bg-brand-50`}>{primary.label}<ArrowRight className="h-4 w-4" /></Link>}
            {tryDemo && <Link to={primary.to} className={`${BUTTON} text-white ring-1 ring-inset ring-white/25 hover:bg-white/10`}>{primary.label}<ArrowRight className="h-4 w-4" /></Link>}
            <a href="#how" className={`${BUTTON} text-white ${tryDemo ? "hover:bg-white/10" : "ring-1 ring-inset ring-white/25 hover:bg-white/10"}`}>See how it works</a>
          </div>
          {tryDemo && <p className="mt-3 text-[13px] text-brand-100/70">No sign-up. You get a private copy of a sample tender built from a real public bidding document.</p>}
          <figure className="relative mx-auto mt-14 max-w-5xl">
            <div className="overflow-hidden rounded-t-xl border border-b-0 border-white/15 bg-white/5 p-2 pb-0 shadow-[0_-20px_80px_-20px_rgba(36,86,200,.6)]">
              <img src="/landing/workbench.png" alt="The Tender Workbench: a page of a public bidding document beside the requirements extracted from it" className="block w-full rounded-t-lg" />
            </div>
          </figure>
        </section>
      </div>
      <p className="border-b border-line bg-canvas px-6 py-3 text-center text-[13px] text-ink-faint">
        A real notice from the PPRA portal in the Tender Workbench: source page, extracted register, and the rule code checks.
      </p>

      <section id="how" className="mx-auto max-w-6xl px-6 py-24">
        <Heading sub="One requirement out of 48 in a public IT equipment tender. Every other one is handled the same way.">From the page to <Accent light>your status</Accent>.</Heading>
        <div className="mt-10"><Trace /></div>
      </section>

      <section id="product" className="border-y border-line bg-canvas">
        <div className="mx-auto max-w-6xl px-6 py-24">
          <Heading>Both sides of the tender, <Accent light>one register</Accent>.</Heading>
          <div className="mt-10 grid gap-4 md:grid-cols-6">
            <Tile className="md:col-span-3" title="Find tenders that fit" text="Public PPRA notices, matched to your company profile.">
              <div className="w-full space-y-2">
                {[["Procurement for IT Equipment", "High"], ["Solar System", "Low"]].map(([name, fit]) => (
                  <div key={name} className="flex items-center justify-between rounded-lg border border-line px-3 py-2 text-[13px]"><span className="truncate font-medium">{name}</span><Chip tone={fit === "High" ? "green" : "slate"}>{fit} relevance</Chip></div>
                ))}
              </div>
            </Tile>
            <Tile className="md:col-span-3" title="See your gaps early" text="Each requirement checked against your certificates, contracts and financials.">
              <div className="flex flex-wrap gap-2"><Chip tone="green">Compliant</Chip><Chip tone="amber">Partially compliant</Chip><Chip tone="red">Expired</Chip><Chip tone="red">Missing</Chip><Chip tone="amber">Needs a person</Chip></div>
            </Tile>
            <Tile className="md:col-span-2" title="Draft from proof" text="Responses written only from your evidence, then challenged.">
              <div className="w-full border-l-2 border-emerald-400 pl-3 text-[13px] leading-5 text-ink-soft">“We hold a valid manufacturer authorisation…” <span className="mt-1.5 block"><Chip tone="green">Supported by cited evidence</Chip></span></div>
            </Tile>
            <Tile className="md:col-span-2" title="Sealed until opening" text="Authorities see a count, nothing else, until the deadline passes.">
              <div className="flex gap-2">{[1, 2, 3].map((n) => <span key={n} className="grid h-14 w-14 place-items-center rounded-xl bg-slate-100 text-ink-faint"><Lock className="h-5 w-5" /></span>)}</div>
            </Tile>
            <Tile className="md:col-span-2" title="Scores you can reproduce" text="One frozen rubric. Marks and arithmetic computed by code.">
              <div className="w-full space-y-2">
                {[["w-[86%]", "bg-brand-500"], ["w-[61%]", "bg-brand-500/60"], ["w-[43%]", "bg-brand-500/35"]].map(([width, color]) => (
                  <div key={width} className="h-2.5 rounded-full bg-slate-100"><div className={`h-full rounded-full ${width} ${color}`} /></div>
                ))}
              </div>
            </Tile>
          </div>
          <figure className="mt-4 overflow-hidden rounded-2xl border border-line bg-white p-2">
            <img src="/landing/agents.png" alt="The Agent Control Center showing each step of a tender analysis with the agent, model and duration" className="block w-full rounded-xl" />
          </figure>
          <p className="mt-3 text-center text-[13px] text-ink-faint">The Agent Control Center: every task, the model that ran it, how long it took, and where it stopped for a person.</p>
        </div>
      </section>

      <section id="amendments" className="relative overflow-hidden bg-brand-900">
        <div aria-hidden="true" className="absolute inset-0" style={GRID} />
        <div className="relative mx-auto grid max-w-6xl items-center gap-12 px-6 py-24 lg:grid-cols-2">
          <div>
            <Heading dark sub="A corrigendum becomes a new version. Only what it touches is checked again, and you see each status before and after.">When the tender changes, <Accent>nothing goes stale quietly</Accent>.</Heading>
            <ul className="mt-6 space-y-2 text-[14px] text-brand-100/85">
              {["Earlier versions stay viewable", "Lodged bids are never edited", "A person approves every change"].map((item) => (
                <li key={item} className="flex items-center gap-2"><Check className="h-4 w-4 text-emerald-300" />{item}</li>
              ))}
            </ul>
          </div>
          <div className="rounded-2xl bg-white p-6 shadow-2xl">
            <div className="flex items-center gap-2 text-[12px] font-semibold"><Chip tone="slate">Version 1</Chip><ArrowRight className="h-3.5 w-3.5 text-ink-faint" /><Chip tone="blue">Version 2</Chip></div>
            <p className="mt-4 font-display text-[22px] leading-8 text-ink">
              …a minimum warranty of <span className="bg-rose-100 text-rose-800 line-through decoration-1">one (01) year</span>{" "}
              <span className="bg-emerald-100 text-emerald-900">three (03) years</span> from the date of delivery.
            </p>
            <div className="mt-5 flex items-center gap-3 border-t border-line pt-4 text-[13px]">
              <span className="font-mono font-semibold">REQ-020</span><Chip tone="green">Compliant</Chip><ArrowRight className="h-3.5 w-3.5 text-ink-faint" /><Chip tone="amber">Partially compliant</Chip>
            </div>
          </div>
        </div>
      </section>

      <section id="control" className="mx-auto max-w-6xl px-6 py-24">
        <Heading sub="Models are good at reading and unreliable at rules. So each does what it is good at.">Who <Accent light>decides</Accent> what.</Heading>
        <div className="mt-10 grid gap-4 md:grid-cols-3">
          {ROLES.map(({ icon: Icon, name, line, tasks, color }) => (
            <div key={name} className="rounded-2xl bg-brand-900 p-6 text-white">
              <Icon className={`h-6 w-6 ${color}`} />
              <div className="mt-4 text-[20px] font-semibold">{name} <span className="font-normal text-brand-100/70">{line}</span></div>
              <ul className="mt-5 space-y-2 border-t border-white/10 pt-5 text-[14px] text-brand-100/85">{tasks.map((task) => <li key={task}>{task}</li>)}</ul>
            </div>
          ))}
        </div>
        <ul className="mt-8 flex flex-wrap gap-x-8 gap-y-2 text-[14px] text-ink-soft">
          {["Your documents are never visible to another organisation", "Models run on our own infrastructure", "Append-only audit trail", "No automatic awards or submissions"].map((item) => (
            <li key={item} className="flex items-center gap-2"><Check className="h-4 w-4 text-emerald-600" />{item}</li>
          ))}
        </ul>
      </section>

      <section className="px-6 pb-24">
        <div className="relative mx-auto max-w-6xl overflow-hidden rounded-3xl bg-brand-900 px-8 py-16 text-center">
          <div aria-hidden="true" className="absolute inset-0" style={GRID} />
          <div aria-hidden="true" className="absolute inset-0 bg-[radial-gradient(50%_80%_at_50%_100%,rgba(36,86,200,.6),transparent)]" />
          <div className="relative">
            <h2 className="text-[34px] font-semibold leading-[1.1] tracking-tight text-white sm:text-[44px]">Start with the tender <Accent>on your desk</Accent>.</h2>
            <div className="mt-8 flex flex-wrap justify-center gap-3">
              <Link to={primary.to} className={`${BUTTON} bg-white text-brand-900 hover:bg-brand-50`}>{me ? primary.label : "Register your organisation"}<ArrowRight className="h-4 w-4" /></Link>
              {!me && <Link to="/login" className={`${BUTTON} text-white ring-1 ring-inset ring-white/25 hover:bg-white/10`}>Sign in</Link>}
            </div>
          </div>
        </div>
      </section>

      <footer className="border-t border-line">
        <div className="mx-auto flex max-w-6xl flex-col items-start justify-between gap-3 px-6 py-8 text-[13px] text-ink-faint md:flex-row md:items-center">
          <Brand />
          <p>Decision support for procurement. It does not submit bids, award contracts or give legal advice.</p>
        </div>
      </footer>
          {launcher && <DemoLauncher onClose={() => setLauncher(false)} />}
    </div>
  );
}
