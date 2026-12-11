"use client";
/* Admin → Night rules: load Club8's full night-rules table (bought × booked, every category, season and room type)
 * from Excel. Always checks first (nothing saved), then loads from the chosen date; the rules in force the day
 * before are closed. Nothing is loaded while any cell has a problem. */
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { FileSpreadsheet, Upload } from "lucide-react";
import { useState } from "react";
import { DateField } from "@/components/DateField";
import { Table, Td, Th, THead, Tr } from "@/components/crm/Table";
import { useToast } from "@/components/crm/Toast";
import { ErrorText, useCan } from "@/components/providers";
import { Alert, Button, Card, Field, Input } from "@/components/ui";
import { api } from "@/lib/api";
import { formatDate, todayIso } from "@/lib/format";

type Result = {
  sheet: string; cells: number; unchanged: number; changed: number; new: number; loaded: boolean; effective_from: string;
  changes: { bought: string; booked: string; from: string; to: string }[];
  errors: string[]; error_count: number; warnings: string[];
};

export function NightRulesImport() {
  const can = useCan();
  const qc = useQueryClient();
  const toast = useToast();
  const [file, setFile] = useState<File | null>(null);
  const [from, setFrom] = useState(todayIso());
  const [result, setResult] = useState<Result | null>(null);
  const send = useMutation({
    mutationFn: (dryRun: boolean) => {
      const fd = new FormData();
      fd.append("file", file as File);
      fd.append("effective_from", from);
      fd.append("dry_run", String(dryRun));
      return api.post<Result>("/admin/night-rules/import", fd);
    },
    onSuccess: (r) => {
      setResult(r);
      if (r.loaded) {
        qc.invalidateQueries({ queryKey: ["master", "deduction-matrix"] });
        toast.success("Night rules loaded", `${r.cells} rules apply from ${formatDate(r.effective_from)}.`);
      }
    },
  });
  if (!can("admin.rates")) return null;
  const checked = result && !result.loaded && result.error_count === 0;
  return (
    <Card title="Import night rules (Excel)" description="Club8’s full table: what the member bought down the side, what they book across the top, nights used per night in each cell (for example the ‘Full table (per night)’ sheet). Check it first; nothing is saved until you load it.">
      <div className="flex flex-col gap-4">
        <div className="grid gap-4 md:grid-cols-[minmax(0,1fr)_auto]">
          <Field label="Excel file (.xlsx)" htmlFor="nr-file">
            <Input id="nr-file" type="file" accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
              onChange={(e) => { setFile(e.target.files?.[0] ?? null); setResult(null); }} />
          </Field>
          <Field label="Applies from" htmlFor="nr-from" hint="Earlier rules end the day before.">
            <DateField id="nr-from" value={from} onChange={(d) => { setFrom(d); setResult(null); }} />
          </Field>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button variant="outline" disabled={!file || send.isPending} onClick={() => send.mutate(true)}><FileSpreadsheet aria-hidden />Check file</Button>
          <Button disabled={!checked || send.isPending} onClick={() => send.mutate(false)}><Upload aria-hidden />Load {result?.cells ?? ""} rules</Button>
        </div>
        <ErrorText error={send.error} />
        {result && (
          <div className="flex flex-col gap-3" data-testid="night-rules-result">
            {result.loaded ? (
              <Alert kind="success" title="Loaded">{result.cells} rules from sheet “{result.sheet}” apply from {formatDate(result.effective_from)}.</Alert>
            ) : result.error_count > 0 ? (
              <Alert kind="error" title={`${result.error_count} problem${result.error_count === 1 ? "" : "s"}: nothing can be loaded`}>
                <ul className="list-disc pl-5">{result.errors.map((e) => <li key={e}>{e}</li>)}</ul>
              </Alert>
            ) : (
              <Alert kind="info" title="Ready to load">
                Sheet “{result.sheet}”: {result.cells} cells; {result.changed} changed, {result.new} new, {result.unchanged} the same as the rules in force on {formatDate(result.effective_from)}.
              </Alert>
            )}
            {result.warnings.map((w) => <Alert key={w} kind="warning">{w}</Alert>)}
            {result.changes.length > 0 && !result.loaded && (
              <Table caption="Changes (first 25)" density="compact">
                <THead><tr><Th>Bought</Th><Th>Booking</Th><Th align="right">Now</Th><Th align="right">New</Th></tr></THead>
                <tbody>{result.changes.map((c) => (
                  <Tr key={`${c.bought}|${c.booked}`}><Td>{c.bought}</Td><Td>{c.booked}</Td><Td align="right" className="tabular-nums text-fg-muted">{c.from}</Td><Td align="right" className="tabular-nums font-medium">{c.to}</Td></Tr>
                ))}</tbody>
              </Table>
            )}
          </div>
        )}
      </div>
    </Card>
  );
}
