"use client";
/* Record-level access in Admin (docs/DECISIONS.md D-ACC-1): which records each role sees, a user's "Reports to" and
 * companies, older leads without a company, and handing members over to another relationship manager. The server
 * checks and logs every change; these screens only collect the choice and a reason. */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowRightLeft, Network } from "lucide-react";
import * as React from "react";
import { Mono } from "@/components/crm/Display";
import { TableSkeleton } from "@/components/crm/States";
import { StatusBadge } from "@/components/crm/StatusBadge";
import { Table, Td, Th, THead, Tr } from "@/components/crm/Table";
import { useToast } from "@/components/crm/Toast";
import { ErrorText, useMaster, useStaff } from "@/components/providers";
import { Alert, Button, Card, Checkbox, Dialog, Empty, Field, Select, Textarea } from "@/components/ui";
import { api } from "@/lib/api";
import { formatDate } from "@/lib/format";

type ScopeList = { scopes: { code: string; label: string }[]; all_records_only: string[] };
type RoleRow = { code: string; name: string; record_scope: string; permissions: string[] };

export function useRecordScopes() {
  return useQuery({ queryKey: ["record-scopes"], queryFn: () => api.get<ScopeList>("/admin/record-scopes"), staleTime: Infinity });
}

/** Admin -> Users & roles: "Who sees which records", one scope per role. */
export function RecordScopeCard({ roles }: { roles: RoleRow[] }) {
  const qc = useQueryClient();
  const toast = useToast();
  const scopes = useRecordScopes();
  const [pending, setPending] = React.useState<{ role: RoleRow; scope: string } | null>(null);
  const [reason, setReason] = React.useState("");
  const save = useMutation({
    mutationFn: () => api.put(`/admin/roles/${pending!.role.code}/scope`, { record_scope: pending!.scope, reason: reason.trim() }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["roles"] }); toast.success(`Record access saved for ${pending!.role.name}`); setPending(null); },
  });
  const label = (c: string) => scopes.data?.scopes.find((s) => s.code === c)?.label ?? c;
  if (!scopes.data) return null;
  return (
    <Card
      title={<span className="inline-flex items-center gap-2"><Network aria-hidden className="size-5 text-primary" />Who sees which records</span>}
      description="Per role. A user with several roles gets the widest. Records outside a user's scope are reported as not found."
    >
      <div className="flex flex-col gap-3">
        <Table caption="Record access per role" density="compact">
          <THead><tr><Th>Role</Th><Th>Sees</Th></tr></THead>
          <tbody>
            {roles.map((r) => (
              <Tr key={r.code}>
                <Td>{r.name}</Td>
                <Td>
                  <Select aria-label={`Records ${r.name} sees`} className="w-auto min-w-48" value={r.record_scope}
                    onChange={(e) => { setReason(""); save.reset(); setPending({ role: r, scope: e.target.value }); }}>
                    {scopes.data.scopes.map((s) => <option key={s.code} value={s.code}>{s.label}</option>)}
                  </Select>
                </Td>
              </Tr>
            ))}
          </tbody>
        </Table>
        <p className="text-sm text-fg-subtle">
          Own company only: the companies linked to the user. Own team: the user&apos;s records and those of everyone who reports to them
          (directly or not), including members whose team manager is any of them. Own records only: members they manage, and leads
          they sell to or entered.
          {" "}{scopes.data.all_records_only.join(" and ")} stay with &quot;All records&quot; roles: they reach every record.
        </p>
      </div>
      <Dialog
        open={pending !== null}
        onClose={() => setPending(null)}
        size="sm"
        title={pending ? `${pending.role.name}: ${label(pending.scope)}` : ""}
        description={pending ? `From "${label(pending.role.record_scope)}". Takes effect at once for everyone with this role.` : undefined}
        footer={<>
          <Button variant="outline" onClick={() => setPending(null)}>Cancel</Button>
          <Button onClick={() => save.mutate()} disabled={reason.trim().length < 5 || save.isPending}>{save.isPending ? "Saving…" : "Save"}</Button>
        </>}
      >
        <div className="flex flex-col gap-3">
          <Field label="Reason for the change" htmlFor="rs-reason" required hint="Recorded in the activity log.">
            <Textarea id="rs-reason" rows={2} value={reason} onChange={(e) => setReason(e.target.value)} />
          </Field>
          <ErrorText error={save.error} />
        </div>
      </Dialog>
    </Card>
  );
}

type TeamUser = { id: string; username: string; full_name: string; reports_to_id?: string | null; company_ids?: string[] };

/** Row action in the users table: "Reports to" and the companies the user works for. */
export function EditTeamAction({ user }: { user: TeamUser }) {
  const qc = useQueryClient();
  const toast = useToast();
  const staff = useStaff();
  const companies = useMaster("companies");
  const [open, setOpen] = React.useState(false);
  const [reportsTo, setReportsTo] = React.useState("");
  const [cos, setCos] = React.useState<string[]>([]);
  const [reason, setReason] = React.useState("");
  const current = user.company_ids ?? [];
  React.useEffect(() => { if (open) { setReportsTo(user.reports_to_id ?? ""); setCos(user.company_ids ?? []); setReason(""); } }, [open, user]);
  const save = useMutation({
    mutationFn: () => api.put<{ warnings: string[] }>(`/admin/users/${user.id}/team`, { reports_to_id: reportsTo || null, company_ids: cos, reason: reason.trim() }),
    onSuccess: (r) => {
      qc.invalidateQueries({ queryKey: ["users"] });
      setOpen(false);
      if (r.warnings.length) toast.error(`Saved for ${user.username}`, { description: r.warnings.join(" ") });
      else toast.success(`Team and companies saved for ${user.username}`);
    },
  });
  const changed = (reportsTo || null) !== (user.reports_to_id ?? null) || [...cos].sort().join() !== [...current].sort().join();
  return (
    <>
      <Button size="sm" variant="ghost" onClick={() => setOpen(true)} aria-label={`Edit team for ${user.username}`}><Network aria-hidden />Team…</Button>
      <Dialog
        open={open}
        onClose={() => { setOpen(false); save.reset(); }}
        size="sm"
        title={`Team for ${user.username}`}
        footer={<>
          <Button variant="outline" onClick={() => setOpen(false)}>Cancel</Button>
          <Button onClick={() => save.mutate()} disabled={!changed || reason.trim().length < 5 || save.isPending}>{save.isPending ? "Saving…" : "Save"}</Button>
        </>}
      >
        <div className="flex flex-col gap-4">
          <Field label="Reports to" htmlFor={`rt-${user.id}`} hint={'Their manager. "Own team" covers everyone below a user in this chain.'}>
            <Select id={`rt-${user.id}`} value={reportsTo} onChange={(e) => setReportsTo(e.target.value)}>
              <option value="">Nobody</option>
              {staff.data?.filter((s) => s.id !== user.id).map((s) => <option key={s.id} value={s.id}>{s.full_name}</option>)}
            </Select>
          </Field>
          <fieldset className="flex flex-col gap-1">
            <legend className="mb-1 text-sm font-medium text-fg">Works for</legend>
            {companies.data?.map((c) => (
              <Checkbox key={c.id} label={c.name} checked={cos.includes(c.id)}
                onChange={(e) => setCos(e.target.checked ? [...cos, c.id] : cos.filter((x) => x !== c.id))} />
            ))}
            <p className="text-xs text-fg-subtle">Used by &quot;Own company only&quot;, and to pre-fill the company of their new leads.</p>
          </fieldset>
          <Field label="Reason for the change" htmlFor={`tr-${user.id}`} required hint="Recorded in the activity log.">
            <Textarea id={`tr-${user.id}`} rows={2} value={reason} onChange={(e) => setReason(e.target.value)} />
          </Field>
          <ErrorText error={save.error} />
        </div>
      </Dialog>
    </>
  );
}

type NoCompanyLead = { id: string; lead_number: string; prospect_name: string; entry_date: string; status: string; salesperson: string | null; version: number };

/** Leads saved before a company was required: visible only to their salesperson, that person's managers and
 * "All records" users until they get one. */
export function LeadsWithoutCompanyCard() {
  const qc = useQueryClient();
  const toast = useToast();
  const companies = useMaster("companies");
  const list = useQuery({ queryKey: ["leads-without-company"], queryFn: () => api.get<NoCompanyLead[]>("/admin/leads-without-company") });
  const [choice, setChoice] = React.useState<Record<string, string>>({});
  const save = useMutation({
    mutationFn: (l: NoCompanyLead) => api.patch(`/leads/${l.id}`, { company_id: choice[l.id], version: l.version }),
    onSuccess: (_r, l) => { qc.invalidateQueries({ queryKey: ["leads-without-company"] }); toast.success(`Company set for ${l.lead_number}`); },
  });
  return (
    <Card title="Leads without a company"
      description="Saved before a company was required. Until they get one, only their salesperson, that person's managers and &quot;All records&quot; users see them.">
      {!list.data ? <TableSkeleton rows={3} cols={5} /> : list.data.length === 0 ? <Empty>Every lead has a company.</Empty> : (
        <div className="flex flex-col gap-2">
          <Table caption="Leads without a company" density="compact">
            <THead><tr><Th>Lead</Th><Th>Prospect</Th><Th>Entry date</Th><Th>Status</Th><Th>Salesperson</Th><Th>Company</Th></tr></THead>
            <tbody>
              {list.data.map((l) => (
                <Tr key={l.id}>
                  <Td><Mono>{l.lead_number}</Mono></Td>
                  <Td>{l.prospect_name}</Td>
                  <Td>{formatDate(l.entry_date)}</Td>
                  <Td><StatusBadge status={l.status} size="sm" /></Td>
                  <Td>{l.salesperson ?? "—"}</Td>
                  <Td>
                    <div className="flex items-center gap-2">
                      <Select aria-label={`Company for ${l.lead_number}`} className="w-auto" value={choice[l.id] ?? ""} onChange={(e) => setChoice({ ...choice, [l.id]: e.target.value })}>
                        <option value="">Choose…</option>
                        {companies.data?.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
                      </Select>
                      <Button size="sm" variant="outline" disabled={!choice[l.id] || save.isPending} onClick={() => save.mutate(l)}>Set</Button>
                    </div>
                  </Td>
                </Tr>
              ))}
            </tbody>
          </Table>
          <ErrorText error={save.error} />
        </div>
      )}
    </Card>
  );
}

type MemberRow = { id: string; membership_number: string; applicant_name: string | null; status: string };

/** Hand members over to another relationship manager: all of one RM's members (within your own scope) or some. */
export function ReassignMembersCard() {
  const qc = useQueryClient();
  const toast = useToast();
  const staff = useStaff();
  const [from, setFrom] = React.useState("");
  const [to, setTo] = React.useState("");
  const [picked, setPicked] = React.useState<string[] | null>(null); // null: all of them
  const [reason, setReason] = React.useState("");
  const members = useQuery({
    queryKey: ["reassign-members", from],
    queryFn: () => api.search<{ items: MemberRow[]; total: number }>("/members/search", { relationship_manager_id: from, page_size: 200, sort: "membership_number" }),
    enabled: !!from,
  });
  const save = useMutation({
    mutationFn: () => api.post<{ count: number }>("/members/reassign", { from_user_id: from, to_user_id: to, member_ids: picked, reason: reason.trim() }),
    onSuccess: (r) => {
      toast.success(`${r.count} member${r.count === 1 ? "" : "s"} handed over`);
      setPicked(null); setReason("");
      qc.invalidateQueries({ queryKey: ["reassign-members"] });
    },
  });
  const items = members.data?.items ?? [];
  const chosen = picked ?? items.map((m) => m.id);
  const name = (id: string) => staff.data?.find((s) => s.id === id)?.full_name ?? "";
  return (
    <Card
      title={<span className="inline-flex items-center gap-2"><ArrowRightLeft aria-hidden className="size-5 text-primary" />Reassign members</span>}
      description="Hand members over to another relationship manager. The new one sees them at once and the old one no longer does. Each member's history records the change and the reason."
    >
      <div className="flex flex-col gap-4">
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="From relationship manager" htmlFor="ra-from">
            <Select id="ra-from" value={from} onChange={(e) => { setFrom(e.target.value); setPicked(null); save.reset(); }}>
              <option value="">Select…</option>
              {staff.data?.map((s) => <option key={s.id} value={s.id}>{s.full_name}</option>)}
            </Select>
          </Field>
          <Field label="To relationship manager" htmlFor="ra-to">
            <Select id="ra-to" value={to} onChange={(e) => setTo(e.target.value)}>
              <option value="">Select…</option>
              {staff.data?.filter((s) => s.id !== from).map((s) => <option key={s.id} value={s.id}>{s.full_name}</option>)}
            </Select>
          </Field>
        </div>
        {from && (!members.data ? <TableSkeleton rows={3} cols={3} /> : items.length === 0 ? <Empty>{name(from)} has no members you can see.</Empty> : (
          <fieldset className="flex flex-col gap-1">
            <legend className="mb-1 text-sm font-medium text-fg">Members of {name(from)} ({chosen.length} of {members.data.total} chosen)</legend>
            {members.data.total > items.length && <Alert kind="info">Showing the first {items.length}. Hand them over, then repeat for the rest.</Alert>}
            <div className="grid max-h-72 gap-x-4 overflow-auto rounded-md border border-border p-2 sm:grid-cols-2">
              {items.map((m) => (
                <Checkbox key={m.id} checked={chosen.includes(m.id)}
                  label={<span><Mono>{m.membership_number}</Mono> {m.applicant_name}</span>}
                  onChange={(e) => setPicked(e.target.checked ? [...chosen, m.id] : chosen.filter((x) => x !== m.id))} />
              ))}
            </div>
          </fieldset>
        ))}
        <Field label="Reason for the hand-over" htmlFor="ra-reason" required hint="Recorded on each member and in the activity log.">
          <Textarea id="ra-reason" rows={2} value={reason} onChange={(e) => setReason(e.target.value)} />
        </Field>
        <div>
          <Button onClick={() => save.mutate()} disabled={!from || !to || chosen.length === 0 || reason.trim().length < 5 || save.isPending}>
            {save.isPending ? "Handing over…" : `Hand over ${chosen.length} member${chosen.length === 1 ? "" : "s"}${to ? ` to ${name(to)}` : ""}`}
          </Button>
        </div>
        <ErrorText error={save.error} />
      </div>
    </Card>
  );
}
