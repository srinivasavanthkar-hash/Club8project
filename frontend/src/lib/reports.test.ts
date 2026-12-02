import { describe, expect, it } from "vitest";
import { compactMoney, filtersFromParams, monthLong, monthShort, reportHref } from "./reports";

describe("report links", () => {
  it("round-trips the period and filters through the address (ids and dates only)", () => {
    const href = reportHref("collections", { preset: "custom", date_from: "2026-04-01", date_to: "2027-03-31", company_id: "c1" });
    expect(href).toBe("/reports/collections?preset=custom&date_from=2026-04-01&date_to=2027-03-31&company_id=c1");
    const f = filtersFromParams(new URLSearchParams(href.split("?")[1]));
    expect(f).toEqual({ preset: "custom", date_from: "2026-04-01", date_to: "2027-03-31", company_id: "c1" });
  });

  it("defaults to this month and leaves empty filters out", () => {
    expect(filtersFromParams(new URLSearchParams(""))).toEqual({ preset: "this_month" });
    expect(reportHref("sales", { preset: "this_fy", company_id: "" })).toBe("/reports/sales?preset=this_fy");
  });
});

describe("chart labels", () => {
  it("uses Indian units for rupees and k / M for other currencies", () => {
    expect(compactMoney(150000, "INR")).toBe("₹1.5L");
    expect(compactMoney(25000000, "INR")).toBe("₹2.5Cr");
    expect(compactMoney(75000, "INR")).toBe("₹75k");
    expect(compactMoney(2500, "USD")).toBe("USD 3k");
    expect(compactMoney(0, "INR")).toBe("₹0");
  });

  it("names months", () => {
    expect(monthShort("2026-11")).toBe("Nov 26");
    expect(monthLong("2027-03")).toBe("Mar 2027");
  });
});
