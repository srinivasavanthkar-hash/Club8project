/**
 * What staff type into a search never appears in a URL (docs/DECISIONS.md D-PRIV-2): global search, the members and
 * leads list searches and an export all send it in a POST body. Every request the browser makes is checked, including
 * the export download. Live stack, signed in; FICTITIOUS search text.
 */
import { expect, test } from "./support/clock";
import { requireIsolatedStack, signIn } from "./support/stack";

test.beforeAll(requireIsolatedStack); // signing in and exporting write activity-log entries

const NAME = "Zorawar Testname";
const PHONE = "9845012399";

test("typed names and phone numbers stay out of every URL", async ({ page }) => {
  await signIn(page, "demo.manager");
  const urls: string[] = [];
  const bodies: string[] = [];
  page.on("request", (r) => {
    urls.push(decodeURIComponent(r.url()));
    if (r.method() === "POST") bodies.push(r.postData() ?? "");
  });

  // global search (top bar)
  const search = page.locator("#global-search");
  const searched = page.waitForRequest((r) => r.method() === "POST" && r.url().endsWith("/api/v1/search"));
  await search.fill(NAME);
  await searched;
  await search.fill(PHONE);
  await page.waitForRequest((r) => r.method() === "POST" && r.url().endsWith("/api/v1/search"));

  // members and leads list searches
  for (const [path, label] of [["/members", "Search (no., name, mobile, email)"], ["/leads", "Search"]] as const) {
    await page.goto(path);
    const listed = page.waitForRequest(
      (r) => r.method() === "POST" && r.url().endsWith(`/api/v1${path}/search`) && (r.postData() ?? "").includes(PHONE),
    );
    await page.getByLabel(label, { exact: true }).fill(PHONE);
    await listed;
    expect(page.url()).not.toContain(PHONE);
  }

  // an export with the search filled in: POST, saved as a file
  await page.goto("/exports");
  await page.locator("#members-q").fill(NAME);
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: /^Download/ }).nth(1).click(); // cards: Leads, Members, …
  expect((await download).suggestedFilename()).toMatch(/^members-\d{4}-\d{2}-\d{2}\.xlsx$/);

  for (const text of [NAME, PHONE, NAME.split(" ")[0]!]) {
    expect(urls.filter((u) => u.includes(text)), `a URL carried "${text}"`).toEqual([]);
  }
  expect(bodies.some((b) => b.includes(PHONE)) && bodies.some((b) => b.includes(NAME))).toBe(true); // sent, in bodies
});
