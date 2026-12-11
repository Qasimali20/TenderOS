import clsx from "clsx";

/** The TENDEROS mark and wordmark. `tone="light"` is for dark backgrounds. */
export function Brand({ tone = "dark", className }: { tone?: "dark" | "light"; className?: string }) {
  return (
    <span className={clsx("inline-flex items-center gap-2.5", className)}>
      <svg viewBox="0 0 32 32" className="h-7 w-7" aria-hidden="true">
        <rect width="32" height="32" rx="7" fill={tone === "light" ? "#2456c8" : "#0c1f4d"} />
        <path d="M8 10h16v3.2h-6.2V24h-3.6V13.2H8z" fill="#fff" />
        <circle cx="24" cy="23" r="2.4" fill="#7fa8ff" />
      </svg>
      <span className={clsx("font-semibold tracking-[0.18em]", tone === "light" ? "text-white" : "text-ink")}>TENDEROS</span>
    </span>
  );
}
