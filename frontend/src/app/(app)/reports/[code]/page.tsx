"use client";
import { useMutation, useQuery } from "@tanstack/react-query";
import { ArrowLeft, FileDown, FileSpreadsheet } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { use, useState } from "react";
import { ClientSuspense } from "@/components/crm/ClientSuspense";
import { PageHeader, usePageTitle } from "@/components/crm/Display";
import { PageSkeleton, TableSkeleton } from "@/components/crm/States";
import { DateField } from "@/components/DateField";
import { ErrorText, useMaster, useStaff } from "@/components/providers";
import { ReportSection } from "@/components/reports/ReportSection";
import { Button, Card, Field, Select } from "@/components/ui";
import { api } from "@/lib/api";
import { formatDate } from "@/lib/format";
import { type Catalogue, filtersFromParams, type Report, type ReportFilters, reportHref } from "@/lib/reports";

function ReportView({ code }: { code: string }) {
  const router = useRouter();
  const sp = useSearchParams();
  const applied = filtersFromParams(new URLSearchParams(sp.toString()));
  const [draft, setDraft] = useState<ReportFilters>(applied);
  const catalogue = useQuery({ queryKey: ["reports-catalogue"], queryFn: () => api.get<Catalogue>("/reports") });
  const companies = useMaster("companies");
  const staff = useStaff();
  const currencies = useMaster("currencies");
  const meta = catalogue.data?.reports.find((r) => r.code === code);
  usePageTitle(meta?.title ?? "Report");

  // The report runs with the applied filters (in the address, ids and dates only), sent in a POST body (D-PRIV-2).
  const report = useQuery({
    queryKey: ["report", code, applied],
    queryFn: () => api.search<Report>(`/reports/${code}`, { ...applied }),
    enabled: applied.preset !== "custom" || (!!applied.date_from && !!applied.date_to),
  });
  const exp = useMutation({ mutationFn: (fmt: "xlsx" | "pdf") => api.download(`/reports/${code}/export`, { ...applied, fmt }) });

  const set = (k: keyof ReportFilters, v: string) => setDraft((d) => ({ ...d, [k]: v }));
  const apply = (e: React.FormEvent) => {
    e.preventDefault();
    const f = draft.preset === "custom" ? draft : { ...draft, date_from: undefined, date_to: undefined };
    router.replace(reportHref(code, f), { scroll: false });
  };
  const r = report.data;

  return (
    <div className="flex flex-col gap-5">
      <Link href="/reports" className="inline-flex w-fit items-center gap-1 text-sm font-medium text-primary hover:underline"><ArrowLeft aria-hidden className="size-4" />All reports</Link>
      <PageHeader
        title={meta?.title ?? "Report"}
        description={meta?.description}
        actions={
          <>
            <Button variant="outline" onClick={() => exp.mutate("xlsx")} disabled={!r || exp.isPending}><FileSpreadsheet aria-hidden />Export to Excel</Button>
            <Button variant="outline" onClick={() => exp.mutate("pdf")} disabled={!r || exp.isPending}><FileDown aria-hidden />Export to PDF</Button>
          </>
        }
      />
      <form onSubmit={apply} className="grid grid-cols-1 gap-3 rounded-lg border border-border bg-surface p-3 sm:grid-cols-2 sm:p-4 lg:grid-cols-4" aria-label="Report filters">
        <Field label="Period" htmlFor="rp">
          <Select id="rp" value={draft.preset} onChange={(e) => set("preset", e.target.value)}>
            {catalogue.data?.presets.map((p) => <option key={p.code} value={p.code}>{p.label}</option>)}
          </Select>
        </Field>
        {draft.preset === "custom" && (
          <>
            <Field label="From" htmlFor="rfrom"><DateField id="rfrom" value={draft.date_from ?? ""} onChange={(v) => set("date_from", v)} /></Field>
            <Field label="To" htmlFor="rto"><DateField id="rto" value={draft.date_to ?? ""} onChange={(v) => set("date_to", v)} /></Field>
          </>
        )}
        <Field label="Company" htmlFor="rc">
          <Select id="rc" value={draft.company_id ?? ""} onChange={(e) => set("company_id", e.target.value)}>
            <option value="">All companies</option>
            {companies.data?.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </Select>
        </Field>
        <Field label="Relationship manager" htmlFor="rrm">
          <Select id="rrm" value={draft.relationship_manager_id ?? ""} onChange={(e) => set("relationship_manager_id", e.target.value)}>
            <option value="">Anyone</option>
            {staff.data?.map((u) => <option key={u.id} value={u.id}>{u.full_name}</option>)}
          </Select>
        </Field>
        <Field label="Team manager" htmlFor="rtm">
          <Select id="rtm" value={draft.team_manager_id ?? ""} onChange={(e) => set("team_manager_id", e.target.value)}>
            <option value="">Anyone</option>
            {staff.data?.map((u) => <option key={u.id} value={u.id}>{u.full_name}</option>)}
          </Select>
        </Field>
        {code !== "nights" && (
          <Field label="Currency" htmlFor="rcur">
            <Select id="rcur" value={draft.currency ?? ""} onChange={(e) => set("currency", e.target.value)}>
              <option value="">All currencies (separate totals)</option>
              {currencies.data?.map((c) => <option key={c.id} value={c.code}>{c.code}</option>)}
            </Select>
          </Field>
        )}
        <div className="flex items-end"><Button type="submit" className="w-full sm:w-auto">Show report</Button></div>
      </form>
      <ErrorText error={report.error ?? exp.error} />
      {r && (
        <div className="flex flex-col gap-1 text-sm text-fg-muted">
          <p><span className="font-medium text-fg">{r.period_label}</span>: {formatDate(r.date_from)} to {formatDate(r.date_to)}{r.filters.length ? ` · ${r.filters.join(" · ")}` : ""}</p>
          {r.notes.map((n) => <p key={n}>{n}</p>)}
        </div>
      )}
      {report.isLoading && <Card padding="none"><TableSkeleton rows={4} cols={5} /></Card>}
      {r?.sections.map((s) => <ReportSection key={s.key} s={s} />)}
    </div>
  );
}

export default function ReportPage({ params }: { params: Promise<{ code: string }> }) {
  const { code } = use(params);
  return (
    <ClientSuspense fallback={<PageSkeleton variant="list" />}>
      <ReportView code={code} />
    </ClientSuspense>
  );
}
