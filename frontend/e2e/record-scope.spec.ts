/**
 * Record-level access in the browser (docs/DECISIONS.md D-ACC-1): with the Sales role set to "Own records only", a
 * salesperson sees their own members in the list and in search, and nothing of anyone else's: not in the list, not in
 * global search, not by opening its address.
 *
 * It changes the Sales role for everyone, so it runs in its own project after all the others
 * (playwright.config.ts: "record-scope") and always puts the role back to "All records". Live isolated stack; the
 * members are the stack's FICTITIOUS demo data.
 */
import { expect, test } from "./support/clock";
import { apiCall, apiSearch, requireIsolatedStack, signIn } from "./support/stack";

test.beforeAll(requireIsolatedStack);

type Row = { id: string; membership_number: string };

test("a salesperson on Own records only sees only their own members", async ({ page }) => {
  // set-up as a manager: one member managed by demo.sales, another by someone else
  await signIn(page, "demo.manager");
  const staff = await apiCall<{ id: string; username: string }[]>(page, "GET", "/admin/staff");
  const id = (u: string) => staff.find((s) => s.username === u)!.id;
  const rows = (await apiSearch<{ items: Row[] }>(page, "/members/search", { page_size: 2, sort: "membership_number" })).items;
  expect(rows.length).toBe(2);
  const [mine, theirs] = rows as [Row, Row];
  for (const [m, rm] of [[mine, "demo.sales"], [theirs, "demo.manager"]] as const) {
    const { version } = await apiCall<{ version: number }>(page, "GET", `/members/${m.id}`);
    await apiCall(page, "PATCH", `/members/${m.id}`, { relationship_manager_id: id(rm), version });
  }

  await signIn(page, "demo.admin");
  await apiCall(page, "PUT", "/admin/roles/SALES/scope", { record_scope: "OWN", reason: "e2e: own records only" });
  try {
    await signIn(page, "demo.sales");
    await page.goto("/members");
    const table = page.getByRole("table");
    await expect(table.getByText(mine.membership_number, { exact: true })).toBeVisible();
    await expect(table.getByText(theirs.membership_number, { exact: true })).toHaveCount(0);

    // the list search finds the own member and not the other one
    const search = page.getByLabel("Search (no., name, mobile, email)", { exact: true });
    await search.fill(theirs.membership_number);
    await expect(page.getByText("No members match these filters.")).toBeVisible();
    await search.fill(mine.membership_number);
    await expect(table.getByText(mine.membership_number, { exact: true })).toBeVisible();

    // global search: the same
    const global = page.locator("#global-search");
    await global.fill(theirs.membership_number);
    await expect(page.getByText(`No members or leads match “${theirs.membership_number}”.`)).toBeVisible();
    await global.fill(mine.membership_number);
    await expect(page.getByRole("option").filter({ hasText: mine.membership_number })).toBeVisible();

    // opening the other member's address: "not found", never "forbidden"
    const r = await page.request.get(`/api/v1/members/${theirs.id}`);
    expect(r.status()).toBe(404);
    await page.goto(`/members/${theirs.id}`);
    await expect(page.getByText("This member could not be loaded.")).toBeVisible();
  } finally {
    await signIn(page, "demo.admin");
    await apiCall(page, "PUT", "/admin/roles/SALES/scope", { record_scope: "ALL", reason: "e2e: back to all records" });
  }
});
