/* Recorded API responses for deterministic visual-regression and accessibility tests.
 * Recorded from the Section 14 demo (FICTITIOUS data only) with:
 *   RECORD_FIXTURES=1 npx playwright test record-fixtures --project=desktop
 * Replayed by mockApi(): GET /api/v1/* and the POST searches are answered from the recording, so these tests need only
 * the Next.js server. */
import type { Page } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";

export const FIXTURE_FILE = path.join(__dirname, "..", "fixtures", "api-recording.json");

/** reportsRecordedAt: when the report responses were added (RECORD_FIXTURES=reports); their screens use that clock. */
export type Recording = { recordedAt: string; reportsRecordedAt?: string; ids: Record<string, string>; responses: Record<string, unknown> };

export const keyOf = (url: URL) => {
  const params = [...url.searchParams.entries()].sort(([a, x], [b, y]) => a.localeCompare(b) || x.localeCompare(y));
  return `${url.pathname}?${new URLSearchParams(params).toString()}`;
};

/** List searches and previews whose filters travel in a POST body (docs/DECISIONS.md D-PRIV-2). */
export const isSearchPost = (url: URL) => url.pathname.endsWith("/search") || url.pathname.endsWith("/cancellation-terms");

/** A report run or the dashboard's Performance figures (filters in the body); never an export. */
export const isReportPost = (url: URL) => url.pathname.startsWith("/api/v1/reports/") && !url.pathname.endsWith("/export");

/** POSTs answered from the recording: the searches, the booking quote, the letter preview and the reports. */
export const isReplayedPost = (url: URL) =>
  isSearchPost(url) || isReportPost(url) || url.pathname.endsWith("/reservations/quote") || url.pathname.endsWith("/admin/letter-templates/preview");

/** Recording key of a POST: for a search, its path plus the body's filters in a stable order (like a GET's query). */
export function recordingKey(url: URL, body: unknown): string {
  if (!isSearchPost(url)) return `POST ${keyOf(url)}`;
  const entries: [string, string][] = [];
  for (const [k, v] of Object.entries((body ?? {}) as Record<string, unknown>)) {
    for (const x of Array.isArray(v) ? v : [v]) if (x !== undefined && x !== null && x !== "") entries.push([k, String(x)]);
  }
  entries.sort(([a, x], [b, y]) => a.localeCompare(b) || x.localeCompare(y));
  return `POST ${url.pathname}?${new URLSearchParams(entries).toString()}`;
}

/** The recording, or an empty stub (tests then skip) when it has not been recorded yet. */
export function loadRecording(): Recording & { missing?: boolean } {
  if (!fs.existsSync(FIXTURE_FILE)) return { recordedAt: new Date().toISOString(), ids: {}, responses: {}, missing: true };
  return JSON.parse(fs.readFileSync(FIXTURE_FILE, "utf8")) as Recording;
}

/** Serve the recording; freeze the clock at the recording time so relative dates ("in 12 days") are stable. */
export async function mockApi(page: Page, rec: Recording, at: string = rec.recordedAt) {
  await page.clock.setFixedTime(new Date(at));
  await page.context().addCookies([{ name: "crm_csrf", value: "visual-test", url: "http://127.0.0.1:3000" }, { name: "crm_csrf", value: "visual-test", url: "http://localhost:3000" }]);
  await page.route("**/api/v1/**", async (route) => {
    const url = new URL(route.request().url());
    const method = route.request().method();
    if (method !== "GET" && !isReplayedPost(url)) {
      return route.fulfill({ status: 204 });
    }
    const key = method === "GET" ? `GET ${keyOf(url)}` : recordingKey(url, route.request().postDataJSON());
    const exact = rec.responses[key];
    const loose = exact ?? Object.entries(rec.responses).find(([k]) => k.startsWith(`${route.request().method()} ${url.pathname}?`))?.[1];
    if (loose === undefined) return route.fulfill({ status: 404, json: { title: "Not recorded", status: 404, detail: "Not recorded", code: "NotRecorded" } });
    return route.fulfill({ status: 200, json: loose });
  });
}
