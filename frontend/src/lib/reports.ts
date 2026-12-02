/** Reports (backend app/reports): shared types, filters and chart colours. */

export type ColKind = "text" | "ref" | "money" | "int" | "nights" | "date" | "pct";
export type ReportColumn = { key: string; label: string; kind: ColKind };
export type ReportRow = Record<string, string | number | null>;
export type ReportSection = {
  key: string;
  title: string;
  columns: ReportColumn[];
  rows: ReportRow[];
  totals: ReportRow[];
  total_rows: number;
  note: string | null;
  link: "member" | "reservation" | null;
};
export type Report = {
  code: string;
  title: string;
  period_label: string;
  date_from: string;
  date_to: string;
  as_of: string;
  filters: string[];
  notes: string[];
  sections: ReportSection[];
};
export type Catalogue = {
  reports: { code: string; title: string; description: string }[];
  presets: { code: string; label: string }[];
};

/** Filters a report runs with. Sent in a POST body (D-PRIV-2); only ids and dates, never typed text. */
export type ReportFilters = {
  preset: string;
  date_from?: string;
  date_to?: string;
  company_id?: string;
  relationship_manager_id?: string;
  team_manager_id?: string;
  currency?: string;
};

const FILTER_KEYS = ["preset", "date_from", "date_to", "company_id", "relationship_manager_id", "team_manager_id", "currency"] as const;

/** Filters from a report page's address (dashboard charts link with the same period and company). */
export function filtersFromParams(sp: URLSearchParams): ReportFilters {
  const f: ReportFilters = { preset: "this_month" };
  for (const k of FILTER_KEYS) {
    const v = sp.get(k);
    if (v) f[k] = v;
  }
  if (f.preset !== "custom" && f.date_from && f.date_to) f.preset = "custom";
  return f;
}

export function reportHref(code: string, f: Partial<ReportFilters>): string {
  const u = new URLSearchParams();
  for (const k of FILTER_KEYS) {
    const v = f[k];
    if (v) u.set(k, v);
  }
  const q = u.toString();
  return `/reports/${code}${q ? `?${q}` : ""}`;
}

/** Categorical colours for the collections chart's five payment groups, in fixed order (never cycled); the values
 * and why they were chosen are the --viz-* tokens in globals.css. */
export const SERIES = ["var(--viz-1)", "var(--viz-2)", "var(--viz-3)", "var(--viz-4)", "var(--viz-5)"] as const;
/** Tooltip swatches for the same slots (static class names, so Tailwind keeps them). */
export const SERIES_SWATCH = ["bg-[var(--viz-1)]", "bg-[var(--viz-2)]", "bg-[var(--viz-3)]", "bg-[var(--viz-4)]", "bg-[var(--viz-5)]"] as const;
/** Single-series charts use the first slot. */
export const SERIES_1 = SERIES[0];
export const VIZ = {
  grid: "var(--viz-grid)",
  axis: "var(--viz-axis)",
  cursor: "var(--viz-cursor)",
  crosshair: "var(--viz-crosshair)",
  surface: "var(--viz-surface)",
} as const;

/** "2026-11" -> "Nov 26" (axis) / "Nov 2026" (tooltip). */
const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
export function monthShort(ym: string): string {
  const [y, m] = ym.split("-");
  return `${MON[Number(m) - 1]} ${y?.slice(2)}`;
}
export function monthLong(ym: string): string {
  const [y, m] = ym.split("-");
  return `${MON[Number(m) - 1]} ${y}`;
}

/** Compact INR for chart axes: 1.5L, 2.3Cr (Indian units); other currencies with k / M. */
export function compactMoney(n: number, currency: string): string {
  const abs = Math.abs(n);
  if (currency === "INR") {
    if (abs >= 1e7) return `₹${(n / 1e7).toFixed(abs >= 1e8 ? 0 : 1)}Cr`;
    if (abs >= 1e5) return `₹${(n / 1e5).toFixed(abs >= 1e6 ? 0 : 1)}L`;
    if (abs >= 1e3) return `₹${(n / 1e3).toFixed(0)}k`;
    return `₹${n}`;
  }
  if (abs >= 1e6) return `${currency} ${(n / 1e6).toFixed(1)}M`;
  if (abs >= 1e3) return `${currency} ${(n / 1e3).toFixed(0)}k`;
  return `${currency} ${n}`;
}
