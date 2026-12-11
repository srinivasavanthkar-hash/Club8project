/**
 * Reports and the dashboard's Performance area (docs/DECISIONS.md D-REP-1, D-REP-2), on the stack's FICTITIOUS demo
 * data: a manager sees the charts with their table views and report links, runs a report, sees one total per currency
 * and exports it to Excel and PDF; a salesperson (report.sales only) sees the Sales performance report and no charts.
 * Read-only apart from the export log entries.
 */
import { expect, test } from "./support/clock";
import { signIn } from "./support/stack";

test("a manager sees the Performance charts, runs a report and exports it @mobile", async ({ page }) => {
  await signIn(page, "demo.manager");
  await page.goto("/");
  const perf = page.getByRole("region", { name: "Performance" });
  await expect(perf.getByRole("heading", { name: "Performance" })).toBeVisible();
  for (const label of ["Collections", "New memberships", "Outstanding ASF", "Overdue EMIs"]) {
    await expect(perf.getByText(label, { exact: true }).first()).toBeVisible();
  }
  const yearly = perf.getByRole("button", { name: "Yearly", exact: true });
  await yearly.click();
  await expect(yearly).toHaveAttribute("aria-pressed", "true");
  await expect(perf.getByText(/FY \d{4}-\d{2}/).first()).toBeVisible();

  // Every chart has a table view with the same months
  const chart = perf.locator("section").filter({ has: page.getByRole("heading", { name: "Collections by month" }) });
  await chart.getByRole("button", { name: "Show as table" }).click();
  await expect(chart.getByRole("table", { name: "Collections by month" })).toBeVisible();
  await expect(chart.getByRole("columnheader", { name: "Down payment" })).toBeVisible();

  // Open the matching report with the same period
  await chart.getByRole("link", { name: "Open report" }).click();
  await expect(page).toHaveURL(/\/reports\/collections\?preset=custom&date_from=\d{4}-04-01/);
  await expect(page.getByRole("heading", { name: "Collections", level: 1 })).toBeVisible();
  const byType = page.locator("section").filter({ has: page.getByRole("heading", { name: "By payment type" }) });
  await expect(byType.getByText(/^Total \(INR\)$/)).toBeVisible();

  // Exports download as files
  const xlsx = page.waitForEvent("download");
  await page.getByRole("button", { name: "Export to Excel" }).click();
  expect((await xlsx).suggestedFilename()).toMatch(/^collections-\d{4}-04-01-to-\d{4}-03-31\.xlsx$/);
  const pdf = page.waitForEvent("download");
  await page.getByRole("button", { name: "Export to PDF" }).click();
  expect((await pdf).suggestedFilename()).toMatch(/\.pdf$/);
});

test("a report's period and filters run from the Reports list", async ({ page }) => {
  await signIn(page, "demo.finance");
  await page.goto("/reports");
  await page.getByRole("link", { name: /Outstanding ASF/ }).click();
  await page.getByLabel("Period", { exact: true }).selectOption("this_fy");
  await page.getByRole("button", { name: "Show report" }).click();
  await expect(page).toHaveURL(/preset=this_fy/);
  await expect(page.getByRole("heading", { name: "By age" })).toBeVisible();
  await expect(page.getByText(/^FY \d{4}-\d{2}$/)).toBeVisible();
  await page.getByLabel("Period", { exact: true }).selectOption("custom");
  await expect(page.getByLabel("From", { exact: true })).toBeVisible();
});

test("a salesperson sees the Sales performance report only, and no Performance charts", async ({ page }) => {
  await signIn(page, "demo.sales");
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Dashboard" })).toBeVisible();
  await expect(page.getByRole("region", { name: "Performance" })).toHaveCount(0);
  await page.getByRole("link", { name: "Reports" }).click(); // report.sales (OPEN_QUESTIONS 54, D-REP-3)
  await expect(page.getByRole("heading", { name: "Reports" })).toBeVisible();
  await expect(page.getByRole("link", { name: /Sales performance/ })).toBeVisible();
  await expect(page.getByRole("link", { name: /Collections|Outstanding ASF|Pending and overdue/ })).toHaveCount(0);
});
