"use client";
import { useQuery } from "@tanstack/react-query";
import { BarChart3, ChevronRight } from "lucide-react";
import Link from "next/link";
import { PageHeader, usePageTitle } from "@/components/crm/Display";
import { ErrorState, PageSkeleton } from "@/components/crm/States";
import { api } from "@/lib/api";
import type { Catalogue } from "@/lib/reports";

export default function ReportsPage() {
  usePageTitle("Reports");
  const { data, error, refetch } = useQuery({ queryKey: ["reports-catalogue"], queryFn: () => api.get<Catalogue>("/reports") });
  if (error) return <ErrorState message="The reports could not be loaded." onRetry={() => refetch()} />;
  if (!data) return <PageSkeleton variant="list" />;
  return (
    <div className="flex flex-col gap-5">
      <PageHeader title="Reports" description="Figures for a period, limited to the records you can see. Every report exports to Excel and PDF, and exports are recorded in the activity log." />
      <ul className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
        {data.reports.map((r) => (
          <li key={r.code}>
            <Link href={`/reports/${r.code}`} className="flex h-full items-start gap-3 rounded-lg border border-border bg-surface p-4 transition-colors hover:border-primary/40 hover:bg-primary-subtle/40">
              <BarChart3 aria-hidden className="mt-0.5 size-5 shrink-0 text-primary" />
              <span className="flex min-w-0 flex-1 flex-col gap-1">
                <span className="font-semibold text-fg">{r.title}</span>
                <span className="text-sm text-fg-muted">{r.description}</span>
              </span>
              <ChevronRight aria-hidden className="mt-0.5 size-4 shrink-0 text-fg-subtle" />
            </Link>
          </li>
        ))}
      </ul>
    </div>
  );
}
