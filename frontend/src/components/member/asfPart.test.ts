import { describe, expect, it } from "vitest";
import { asfPartTotal } from "./FinanceTab";

// ASF 12,000 + 5% GST = 12,600; 4,000 base (4,200 with GST) already paid
const preset = { type: "ASF" as const, asf_charge_id: "x", base: "8000.00", balance: "8400.00", gst_rate: "5.0000", year: 2026 };

describe("ASF part payment preview (D-14 revised)", () => {
  it("adds GST at the charge's rate to a part payment", () => {
    expect(asfPartTotal("3333.33", preset)).toEqual({ gst: "166.67", total: "3500.00" });
  });
  it("the part that clears the balance takes exactly the GST still owed", () => {
    expect(asfPartTotal("8000.00", preset)).toEqual({ gst: "400.00", total: "8400.00" });
    expect(asfPartTotal("8000", { ...preset, balance: "8399.99" })).toEqual({ gst: "399.99", total: "8399.99" });
  });
  it("shows nothing for an amount that is not a number", () => {
    expect(asfPartTotal("", preset)).toBeNull();
    expect(asfPartTotal("12,000", preset)).toBeNull();
  });
});
