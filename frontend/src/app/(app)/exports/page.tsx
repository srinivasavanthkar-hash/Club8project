"use client";
import { useMutation } from "@tanstack/react-query";
import { Download, FileSpreadsheet } from "lucide-react";
import { useState } from "react";
import { PageHeader } from "@/components/crm/Display";
import { ErrorText } from "@/components/providers";
import { Button, Card, Field, Input, Select } from "@/components/ui";
import { api } from "@/lib/api";
import { humanize } from "@/lib/format";
import { DateField } from "@/components/DateField";

const EXPORTS = [
  { id: "leads", label: "Leads", filters: ["status", "date_from", "date_to"] },
  { id: "members", label: "Members", filters: ["status", "q"] },
  { id: "payments", label: "Payments", filters: ["payment_type", "date_from", "date_to"] },
  { id: "reservations", label: "Reservations", filters: ["status", "check_in_from", "check_in_to"] },
  { id: "entitlement", label: "Entitlement balances", filters: ["status"] },
  { id: "activity-log", label: "Activity log", filters: ["action", "date_from", "date_to"] },
];

export default function ExportsPage() {
  const [fmt, setFmt] = useState("xlsx");
  const [f, setF] = useState<Record<string, string>>({});
  // Filters go in the request body (POST), never in the address: a search can hold a name or phone number.
  const run = useMutation({
    mutationFn: (x: (typeof EXPORTS)[number]) =>
      api.download(`/exports/${x.id}`, { fmt, ...Object.fromEntries(x.filters.map((k) => [k, f[`${x.id}.${k}`]])) }),
  });
  return (
    <div className="flex flex-col gap-5">
      <PageHeader
        title="Exports"
        description="Every export is recorded in the activity log with its filters."
        actions={
          <Field label="Format" htmlFor="xf" className="w-40"><Select id="xf" value={fmt} onChange={(e) => setFmt(e.target.value)}><option value="xlsx">Excel</option><option value="csv">CSV</option></Select></Field>
        }
      />
      <ErrorText error={run.error} />
      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        {EXPORTS.map((x) => (
          <Card key={x.id} title={<span className="flex items-center gap-2"><FileSpreadsheet aria-hidden className="size-4 text-fg-subtle" />{x.label}</span>}>
            <div className="flex flex-col gap-3">
              {x.filters.map((k) => (
                <Field key={k} label={humanize(k).replace(/^Q$/, "Search")} htmlFor={`${x.id}-${k}`}>
                  {k.includes("date") || k.includes("from") || k.includes("_to")
                    ? <DateField id={`${x.id}-${k}`} value={f[`${x.id}.${k}`] ?? ""} onChange={(v) => setF({ ...f, [`${x.id}.${k}`]: v })} />
                    : <Input id={`${x.id}-${k}`} value={f[`${x.id}.${k}`] ?? ""} onChange={(e) => setF({ ...f, [`${x.id}.${k}`]: e.target.value })} />}
                </Field>
              ))}
              <Button className="mt-1" onClick={() => run.mutate(x)} disabled={run.isPending}>
                <Download aria-hidden />{run.isPending && run.variables?.id === x.id ? "Preparing…" : `Download ${fmt === "xlsx" ? "Excel" : "CSV"}`}
              </Button>
            </div>
          </Card>
        ))}
      </div>
    </div>
  );
}
