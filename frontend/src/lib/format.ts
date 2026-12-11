export const titleCase = (value: string | null | undefined) =>
  (value ?? "").replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase());

export const money = (value: number | null | undefined) =>
  value == null ? "Not published" : `PKR ${Math.round(value).toLocaleString("en-US")}`;

export function dateTime(value: string | null | undefined, withTime = true): string {
  if (!value) return "-";
  return new Date(value).toLocaleString("en-GB", {
    day: "2-digit", month: "short", year: "numeric", ...(withTime ? { hour: "2-digit", minute: "2-digit" } : {}),
    timeZone: "Asia/Karachi",
  }) + (withTime ? " PKT" : "");
}

export function daysLeft(value: string | null): string {
  if (!value) return "";
  const remaining = new Date(value).getTime() - Date.now();
  if (remaining <= 0) return "closed";
  const days = Math.floor(remaining / 86_400_000);
  return days === 0 ? "closes today" : `${days} day${days === 1 ? "" : "s"} left`;
}

export const duration = (ms: number | null | undefined) =>
  ms == null ? "-" : ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(ms < 10_000 ? 1 : 0)} s`;

export const ROLE_LABEL: Record<string, string> = {
  supplier_admin: "Supplier administrator", bid_manager: "Bid manager", procurement_officer: "Procurement officer",
  evaluator: "Evaluator", approver: "Procurement approver", platform_admin: "Platform administrator",
};
