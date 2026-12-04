"use client";
import Link from "next/link";
import { Money } from "@/components/crm/Display";
import { Table, Td, Th, THead, Tr } from "@/components/crm/Table";
import { Card, Empty } from "@/components/ui";
import { formatDate, formatNights } from "@/lib/format";
import type { ReportColumn, ReportRow, ReportSection as Section } from "@/lib/reports";

const NUMERIC = new Set(["money", "int", "nights", "pct"]);

/** Money columns are in the row's own currency, so a section with money shows a Currency column (never summed). */
function columns(s: Section): ReportColumn[] {
  if (!s.columns.some((c) => c.kind === "money")) return s.columns;
  const [first, ...rest] = s.columns;
  return first ? [first, { key: "currency", label: "Currency", kind: "text" }, ...rest] : s.columns;
}

/** References, dates and figures never wrap mid-value. */
const NOWRAP = new Set(["ref", "date", "money", "int", "nights", "pct"]);

function Cell({ c, row, link, first, total }: { c: ReportColumn; row: ReportRow; link: Section["link"]; first: boolean; total?: boolean }) {
  const v = row[c.key];
  if (v === null || v === undefined || v === "") return total ? null : <span className="text-fg-subtle">—</span>;
  if (total && first) return <span className="whitespace-nowrap">{String(v)}</span>;
  if (c.kind === "money") return <Money value={String(v)} currency={String(row.currency ?? "INR")} />;
  if (c.kind === "int") return <>{Number(v).toLocaleString("en-IN")}</>;
  if (c.kind === "nights") return <>{formatNights(String(v))}</>;
  if (c.kind === "pct") return <>{v}%</>;
  if (c.kind === "date") return <>{formatDate(String(v))}</>;
  if (c.kind === "ref") {
    const href =
      link === "member" && row.member_id && c.key === "membership_number" ? `/members/${row.member_id}`
        : link === "reservation" && row.reservation_id && c.key === "reservation_number" ? `/reservations/${row.reservation_id}`
          : null;
    const cls = "font-mono text-sm font-medium";
    return href ? <Link href={href} className={`${cls} text-primary hover:underline`}>{String(v)}</Link> : <span className={cls}>{String(v)}</span>;
  }
  return <span className={first ? "font-medium" : undefined}>{String(v)}</span>;
}

export function ReportSection({ s }: { s: Section }) {
  const cols = columns(s);
  const cut = s.total_rows > s.rows.length;
  return (
    <Card
      title={s.title}
      padding="none"
      actions={<span className="text-sm text-fg-muted tabular-nums">{s.total_rows.toLocaleString("en-IN")} {s.total_rows === 1 ? "row" : "rows"}</span>}
    >
      {s.note && <p className="border-b border-border px-4 py-2 text-sm text-fg-muted">{s.note}</p>}
      {s.rows.length === 0 ? (
        <Empty className="py-6">Nothing in this period.</Empty>
      ) : (
        <Table caption={s.title} className="rounded-none border-0" density="compact" maxHeight>
          <THead>
            <tr>{cols.map((c) => <Th key={c.key} align={NUMERIC.has(c.kind) ? "right" : "left"} scope="col">{c.label}</Th>)}</tr>
          </THead>
          <tbody>
            {s.rows.map((row, i) => (
              <Tr key={i}>
                {cols.map((c, j) => <Td key={c.key} align={NUMERIC.has(c.kind) ? "right" : "left"} className={NOWRAP.has(c.kind) ? "whitespace-nowrap" : undefined}><Cell c={c} row={row} link={s.link} first={j === 0} /></Td>)}
              </Tr>
            ))}
          </tbody>
          {s.totals.length > 0 && (
            <tfoot className="border-t-2 border-fg/70 bg-surface-sunken font-semibold">
              {s.totals.map((row, i) => (
                <tr key={i}>
                  {cols.map((c, j) => <Td key={c.key} align={NUMERIC.has(c.kind) ? "right" : "left"} className={NOWRAP.has(c.kind) ? "whitespace-nowrap" : undefined}><Cell c={c} row={row} link={null} first={j === 0} total /></Td>)}
                </tr>
              ))}
            </tfoot>
          )}
        </Table>
      )}
      {cut && (
        <p className="border-t border-border px-4 py-2 text-sm text-fg-muted">
          Showing the first {s.rows.length.toLocaleString("en-IN")} of {s.total_rows.toLocaleString("en-IN")} rows. The totals cover them all; export to Excel for every row.
        </p>
      )}
    </Card>
  );
}
