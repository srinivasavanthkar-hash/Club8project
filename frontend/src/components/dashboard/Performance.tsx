"use client";
/* Dashboard "Performance" area (report.view): headline figures against the previous period, and four charts that
 * each link to their report with the same period. Colours from lib/reports SERIES (validated categorical order);
 * every chart has a legend or a title naming its one series, values in its tooltip, and a table view. */
import { useQuery } from "@tanstack/react-query";
import { ArrowDownRight, ArrowRight, ArrowUpRight, Minus, Table2 } from "lucide-react";
import Link from "next/link";
import * as React from "react";
import {
  Bar, BarChart, CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";
import { ErrorState } from "@/components/crm/States";
import { Table, Td, Th, THead, Tr } from "@/components/crm/Table";
import { Button, Card, Empty, Select } from "@/components/ui";
import { api } from "@/lib/api";
import { formatDate, formatMoney } from "@/lib/format";
import { compactMoney, monthLong, monthShort, reportHref, SERIES, SERIES_1, SERIES_SWATCH, VIZ } from "@/lib/reports";
import { cn } from "@/lib/utils";

type Compare = { currency: string; current: string; previous: string; change_pct: string | null };
type Perf = {
  period: "MONTH" | "HALF" | "YEAR";
  current: { label: string; from: string; to: string };
  previous: { label: string; from: string; to: string };
  headline: {
    collections: Compare[];
    new_memberships: { current: number; previous: number; change_pct: string | null; value: Compare[] };
    outstanding_asf: Compare[];
    overdue_emis: { current: number; previous: number; change_pct: string | null; amount: Compare[] };
  };
  months: string[];
  charts: {
    collections: Record<string, Record<string, Record<string, string>>>;
    new_memberships: Record<string, { count: number; value: Record<string, string> }>;
    overdue_trend: { month: string; count: number | null; amount: Record<string, string> }[];
    asf_ageing: { bucket: string; currency: string; count: number; amount: string }[];
    buckets: string[];
    payment_groups: string[];
  };
  chart_range: { from: string; to: string };
};

const PERIODS = [
  { id: "MONTH", label: "Monthly" },
  { id: "HALF", label: "Half-yearly" },
  { id: "YEAR", label: "Yearly" },
] as const;

const AXIS = { fontSize: 12, fill: VIZ.axis }; // design-tokens-allow: SVG tick size for Recharts (12px = text-xs)
const GRID = VIZ.grid;

/** ▲ / ▼ with the % change, in words for screen readers. `upIsGood` sets the tone (more overdue is bad). */
function Change({ pct, upIsGood, prevLabel }: { pct: string | null; upIsGood: boolean; prevLabel: string }) {
  if (pct === null) return <span className="text-fg-subtle">No figure for {prevLabel}</span>;
  const n = Number(pct);
  const Icon = n > 0 ? ArrowUpRight : n < 0 ? ArrowDownRight : Minus;
  const good = n === 0 ? null : (n > 0) === upIsGood;
  return (
    <span className={cn("inline-flex items-center gap-0.5 font-medium", good === true && "text-success", good === false && "text-danger", good === null && "text-fg-muted")}>
      <Icon aria-hidden className="size-3.5" />
      <span aria-hidden>{n > 0 ? "▲" : n < 0 ? "▼" : ""}</span>
      <span className="sr-only">{n > 0 ? "up" : n < 0 ? "down" : "no change"}</span>
      {Math.abs(n).toFixed(1)}%<span className="font-normal text-fg-subtle">&nbsp;vs {prevLabel}</span>
    </span>
  );
}

function Headline({ label, value, sub, change, href }: { label: string; value: React.ReactNode; sub?: React.ReactNode; change: React.ReactNode; href: string }) {
  return (
    <Link href={href} className="flex min-w-0 flex-col gap-1 rounded-lg border border-border bg-surface px-4 py-3 transition-colors hover:border-primary/40 hover:bg-primary-subtle/40">
      <span className="text-xs font-medium text-fg-muted">{label}</span>
      <span className="text-xl font-semibold tabular-nums leading-7 text-fg">{value}</span>
      {sub && <span className="truncate text-xs text-fg-subtle">{sub}</span>}
      <span className="text-xs">{change}</span>
    </Link>
  );
}

/** Per-currency figures on one line each; never added together. */
function MoneyLines({ items, empty = "₹0.00" }: { items: Compare[]; empty?: string }) {
  if (!items.length) return <>{empty}</>;
  return <>{items.map((c) => <span key={c.currency} className="block">{formatMoney(c.current, c.currency)}</span>)}</>;
}

function ChartCard({ title, description, href, table, children, empty }: { title: string; description: string; href: string; table: React.ReactNode; children: React.ReactNode; empty?: string | false }) {
  const [asTable, setAsTable] = React.useState(false);
  if (empty) {
    return (
      <Card title={title} description={description}
        actions={<Link href={href} className="inline-flex items-center gap-1 text-sm font-medium text-primary hover:underline">Open report<ArrowRight aria-hidden className="size-3.5" /></Link>}>
        <Empty className="flex h-60 items-center justify-center">{empty}</Empty>
      </Card>
    );
  }
  return (
    <Card
      title={title}
      description={description}
      actions={
        <>
          <Button variant="ghost" size="sm" onClick={() => setAsTable((v) => !v)} aria-pressed={asTable}><Table2 aria-hidden />{asTable ? "Show chart" : "Show as table"}</Button>
          <Link href={href} className="inline-flex items-center gap-1 text-sm font-medium text-primary hover:underline">Open report<ArrowRight aria-hidden className="size-3.5" /></Link>
        </>
      }
    >
      {asTable ? table : <div className="h-60 w-full">{children}</div>}
    </Card>
  );
}

function TooltipBox({ title, lines }: { title: string; lines: { label: string; value: string; swatch?: string }[] }) {
  return (
    <div className="rounded-md border border-border bg-surface-raised px-3 py-2 text-sm shadow-md">
      <p className="mb-1 font-medium text-fg">{title}</p>
      {lines.map((l) => (
        <p key={l.label} className="flex items-center gap-2 text-fg-muted">
          {l.swatch && <span aria-hidden className={cn("size-2.5 rounded-sm", l.swatch)} />}
          <span>{l.label}</span>
          <span className="ml-auto pl-3 font-medium tabular-nums text-fg">{l.value}</span>
        </p>
      ))}
    </div>
  );
}

export function Performance() {
  const [period, setPeriod] = React.useState<Perf["period"]>("MONTH");
  const { data, error, refetch, isLoading } = useQuery({
    queryKey: ["performance", period],
    queryFn: () => api.post<Perf>("/reports/performance", { period }),
  });
  const currencies = React.useMemo(() => Object.keys(data?.charts.collections ?? {}).sort((a, b) => (a === "INR" ? -1 : b === "INR" ? 1 : a.localeCompare(b))), [data]);
  const [chosen, setChosen] = React.useState("INR");
  const currency = currencies.includes(chosen) ? chosen : (currencies[0] ?? "INR");

  const header = (
    <div className="flex flex-wrap items-center justify-between gap-3">
      <div>
        <h2 className="text-lg font-semibold text-fg">Performance</h2>
        {data && <p className="text-sm text-fg-muted">{data.current.label} ({formatDate(data.current.from)} to {formatDate(data.current.to)}), compared with {data.previous.label}</p>}
      </div>
      <div role="group" aria-label="Period" className="inline-flex rounded-md border border-border bg-surface p-0.5">
        {PERIODS.map((p) => (
          <button key={p.id} type="button" aria-pressed={period === p.id} onClick={() => setPeriod(p.id)}
            className={cn("rounded px-3 py-1.5 text-sm font-medium touch:min-h-11", period === p.id ? "bg-primary text-fg-on-fill" : "text-fg-muted hover:bg-surface-sunken")}>
            {p.label}
          </button>
        ))}
      </div>
    </div>
  );
  if (error) return <section aria-label="Performance" className="flex flex-col gap-3">{header}<ErrorState message="The performance figures could not be loaded." onRetry={() => refetch()} /></section>;
  if (isLoading || !data) return <section aria-label="Performance" className="flex flex-col gap-3">{header}<div className="h-28 animate-pulse rounded-lg bg-surface-sunken" /></section>;

  const h = data.headline;
  const prev = data.previous.label;
  const cur = { preset: "custom", date_from: data.current.from, date_to: data.current.to };
  const range = { preset: "custom", date_from: data.chart_range.from, date_to: data.chart_range.to };
  const first = (xs: Compare[]) => xs.find((x) => x.currency === "INR") ?? xs[0];
  const groups = data.charts.payment_groups;

  const collRows = data.months.map((m) => {
    const cell = data.charts.collections[currency]?.[m] ?? {};
    return { month: m, ...Object.fromEntries(groups.map((g) => [g, Number(cell[g] ?? 0)])) } as Record<string, number | string>;
  });
  const salesRows = data.months.map((m) => ({ month: m, count: data.charts.new_memberships[m]?.count ?? 0, value: data.charts.new_memberships[m]?.value ?? {} }));
  const ageing = data.charts.buckets.map((b) => {
    const r = data.charts.asf_ageing.find((x) => x.bucket === b && x.currency === currency);
    return { bucket: b, amount: Number(r?.amount ?? 0), count: r?.count ?? 0, raw: r?.amount ?? "0" };
  });
  const trend = data.charts.overdue_trend;

  return (
    <section aria-label="Performance" className="flex flex-col gap-3">
      {header}
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <Headline label="Collections" href={reportHref("collections", cur)} value={<MoneyLines items={h.collections} />}
          change={<Change pct={first(h.collections)?.change_pct ?? null} upIsGood prevLabel={prev} />} />
        <Headline label="New memberships" href={reportHref("sales", cur)} value={h.new_memberships.current.toLocaleString("en-IN")}
          sub={h.new_memberships.value.map((v) => formatMoney(v.current, v.currency)).join(" · ") || "No sales yet"}
          change={<Change pct={h.new_memberships.change_pct} upIsGood prevLabel={prev} />} />
        <Headline label="Outstanding ASF" href={reportHref("outstanding-asf", { preset: "this_fy" })} value={<MoneyLines items={h.outstanding_asf} />}
          sub="Unpaid today" change={<Change pct={first(h.outstanding_asf)?.change_pct ?? null} upIsGood={false} prevLabel={`end of ${prev}`} />} />
        <Headline label="Overdue EMIs" href={reportHref("pending-payments", { preset: "this_month" })} value={h.overdue_emis.current.toLocaleString("en-IN")}
          sub={h.overdue_emis.amount.map((v) => formatMoney(v.current, v.currency)).join(" · ") || "Nothing overdue"}
          change={<Change pct={h.overdue_emis.change_pct} upIsGood={false} prevLabel={`end of ${prev}`} />} />
      </div>

      {currencies.length > 1 && (
        <label className="flex w-fit items-center gap-2 text-sm text-fg-muted">
          Charts in
          <Select value={currency} onChange={(e) => setChosen(e.target.value)} className="h-8 w-24">
            {currencies.map((c) => <option key={c} value={c}>{c}</option>)}
          </Select>
          <span className="text-fg-subtle">(currencies are never added together)</span>
        </label>
      )}

      <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
        <ChartCard title="Collections by month" description={`Money received, by payment type (${currency})`} href={reportHref("collections", range)}
          empty={collRows.every((r) => groups.every((g) => !r[g])) && "No money received in these months."}
          table={<SimpleTable caption="Collections by month" head={["Month", ...groups]} rows={collRows.map((r) => [monthLong(String(r.month)), ...groups.map((g) => formatMoney(String(r[g]), currency))])} />}>
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={collRows} margin={{ top: 8, right: 8, bottom: 0, left: 0 }} barCategoryGap="25%">
              <CartesianGrid vertical={false} stroke={GRID} />
              <XAxis dataKey="month" tickFormatter={monthShort} tick={AXIS} tickLine={false} axisLine={{ stroke: GRID }} interval="preserveStartEnd" />
              <YAxis tickFormatter={(v: number) => compactMoney(v, currency)} tick={AXIS} tickLine={false} axisLine={false} width={56} />
              <Tooltip cursor={{ fill: VIZ.cursor }} content={({ active, payload, label }) => active && payload?.length ? (
                <TooltipBox title={monthLong(String(label))} lines={[
                  ...groups.map((g, i) => ({ label: g, value: formatMoney(String(payload[0]?.payload[g] ?? 0), currency), swatch: SERIES_SWATCH[i] })),
                  { label: "Total", value: formatMoney(String(groups.reduce((s, g) => s + Number(payload[0]?.payload[g] ?? 0), 0)), currency) },
                ]} />) : null} />
              {/* stack order, and text in text colours (the swatch carries the series colour) */}
              <Legend iconType="square" iconSize={10} itemSorter={null}
                formatter={(value: string) => <span className="text-xs text-fg-muted">{value}</span>} />
              {groups.map((g, i) => (
                <Bar key={g} dataKey={g} stackId="c" fill={SERIES[i]} stroke={VIZ.surface} strokeWidth={1} isAnimationActive={false}
                  radius={i === groups.length - 1 ? [3, 3, 0, 0] : 0} />
              ))}
            </BarChart>
          </ResponsiveContainer>
        </ChartCard>

        <ChartCard title="New memberships by month" description="Memberships sold (by purchase date)" href={reportHref("sales", range)}
          empty={salesRows.every((r) => !r.count) && "No memberships sold in these months."}
          table={<SimpleTable caption="New memberships by month" head={["Month", "Memberships", "Value"]} rows={salesRows.map((r) => [monthLong(r.month), String(r.count), Object.entries(r.value).map(([c, v]) => formatMoney(v, c)).join(" · ") || "—"])} />}>
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={salesRows} margin={{ top: 8, right: 8, bottom: 0, left: 0 }} barCategoryGap="30%">
              <CartesianGrid vertical={false} stroke={GRID} />
              <XAxis dataKey="month" tickFormatter={monthShort} tick={AXIS} tickLine={false} axisLine={{ stroke: GRID }} interval="preserveStartEnd" />
              <YAxis allowDecimals={false} tick={AXIS} tickLine={false} axisLine={false} width={40} />
              <Tooltip cursor={{ fill: VIZ.cursor }} content={({ active, payload, label }) => active && payload?.length ? (
                <TooltipBox title={monthLong(String(label))} lines={[
                  { label: "Memberships", value: String(payload[0]?.payload.count ?? 0), swatch: SERIES_SWATCH[0] },
                  ...Object.entries((payload[0]?.payload.value ?? {}) as Record<string, string>).map(([c, v]) => ({ label: `Value (${c})`, value: formatMoney(v, c) })),
                ]} />) : null} />
              <Bar dataKey="count" name="Memberships" fill={SERIES_1} radius={[3, 3, 0, 0]} isAnimationActive={false} />
            </BarChart>
          </ResponsiveContainer>
        </ChartCard>

        <ChartCard title="Outstanding ASF by age" description={`ASF raised ${formatDate(data.chart_range.from)} to ${formatDate(data.chart_range.to)} and still unpaid (${currency})`} href={reportHref("outstanding-asf", range)}
          empty={ageing.every((a) => !a.count) && "No unpaid ASF was raised in these months."}
          table={<SimpleTable caption="Outstanding ASF by age" head={["Age", "Charges", "Outstanding"]} rows={ageing.map((a) => [a.bucket, String(a.count), formatMoney(a.raw, currency)])} />}>
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={ageing} margin={{ top: 8, right: 8, bottom: 0, left: 0 }} barCategoryGap="30%">
              <CartesianGrid vertical={false} stroke={GRID} />
              <XAxis dataKey="bucket" tick={AXIS} tickLine={false} axisLine={{ stroke: GRID }} />
              <YAxis tickFormatter={(v: number) => compactMoney(v, currency)} tick={AXIS} tickLine={false} axisLine={false} width={56} />
              <Tooltip cursor={{ fill: VIZ.cursor }} content={({ active, payload, label }) => active && payload?.length ? (
                <TooltipBox title={String(label)} lines={[
                  { label: "Outstanding", value: formatMoney(String(payload[0]?.payload.raw ?? "0"), currency), swatch: SERIES_SWATCH[0] },
                  { label: "Charges", value: String(payload[0]?.payload.count ?? 0) },
                ]} />) : null} />
              <Bar dataKey="amount" name="Outstanding" fill={SERIES_1} radius={[3, 3, 0, 0]} isAnimationActive={false} />
            </BarChart>
          </ResponsiveContainer>
        </ChartCard>

        <ChartCard title="Overdue EMIs" description="EMIs overdue at the end of each month (today for this month)" href={reportHref("pending-payments", { preset: "this_month" })}
          empty={trend.every((t) => !t.count) && "No EMIs were overdue at the end of these months."}
          table={<SimpleTable caption="Overdue EMIs" head={["Month", "Overdue EMIs", "Amount"]} rows={trend.map((t) => [monthLong(t.month), t.count === null ? "—" : String(t.count), Object.entries(t.amount).map(([c, v]) => formatMoney(v, c)).join(" · ") || "—"])} />}>
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={trend} margin={{ top: 8, right: 12, bottom: 0, left: 0 }}>
              <CartesianGrid vertical={false} stroke={GRID} />
              <XAxis dataKey="month" tickFormatter={monthShort} tick={AXIS} tickLine={false} axisLine={{ stroke: GRID }} interval="preserveStartEnd" />
              <YAxis allowDecimals={false} tick={AXIS} tickLine={false} axisLine={false} width={40} />
              <Tooltip cursor={{ stroke: VIZ.crosshair, strokeDasharray: "3 3" }} content={({ active, payload, label }) => active && payload?.length && payload[0]?.payload.count !== null ? (
                <TooltipBox title={monthLong(String(label))} lines={[
                  { label: "Overdue EMIs", value: String(payload[0]?.payload.count), swatch: SERIES_SWATCH[0] },
                  ...Object.entries((payload[0]?.payload.amount ?? {}) as Record<string, string>).map(([c, v]) => ({ label: `Amount (${c})`, value: formatMoney(v, c) })),
                ]} />) : null} />
              <Line dataKey="count" name="Overdue EMIs" stroke={SERIES_1} strokeWidth={2} dot={{ r: 4, fill: SERIES_1, stroke: VIZ.surface, strokeWidth: 2 }}
                activeDot={{ r: 5 }} connectNulls={false} isAnimationActive={false} />
            </LineChart>
          </ResponsiveContainer>
        </ChartCard>
      </div>
    </section>
  );
}

function SimpleTable({ caption, head, rows }: { caption: string; head: string[]; rows: string[][] }) {
  return (
    <Table caption={caption} density="compact" className="max-h-60">
      <THead><tr>{head.map((x, i) => <Th key={x} align={i === 0 ? "left" : "right"} scope="col">{x}</Th>)}</tr></THead>
      <tbody>{rows.map((r) => <Tr key={r[0]}>{r.map((c, i) => <Td key={i} align={i === 0 ? "left" : "right"}>{c}</Td>)}</Tr>)}</tbody>
    </Table>
  );
}
