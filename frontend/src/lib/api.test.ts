import { renderHook } from "@testing-library/react";
import { vi } from "vitest";
import { api, compact } from "@/lib/api";
import { useListState } from "@/lib/useListState";

afterEach(() => {
  vi.restoreAllMocks();
  window.history.replaceState(null, "", "/");
});

function okJson(body: unknown) {
  return new Response(JSON.stringify(body), { status: 200, headers: { "content-type": "application/json" } });
}

describe("searches send what was typed in the body, never in the URL (D-PRIV-2)", () => {
  it("api.search POSTs the filters as JSON with the CSRF header, leaving empty filters out", async () => {
    document.cookie = "crm_csrf=tok123";
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(okJson({ items: [], total: 0 }));
    await api.search("/members/search", { q: "Asha Rao 9845012345", status: "", company_id: undefined, page: 2 });
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("/api/v1/members/search");
    expect(url).not.toContain("?");
    expect(init.method).toBe("POST");
    expect(JSON.parse(String(init.body))).toEqual({ q: "Asha Rao 9845012345", page: 2 });
    expect((init.headers as Record<string, string>)["X-CSRF-Token"]).toBe("tok123");
  });

  it("api.download POSTs export filters and saves the returned file", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response("a,b\n", { status: 200, headers: { "content-disposition": 'attachment; filename="members-2026-11-16.csv"' } }),
    );
    const createUrl = vi.fn(() => "blob:x");
    Object.assign(URL, { createObjectURL: createUrl, revokeObjectURL: vi.fn() });
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    await api.download("/exports/members", { fmt: "csv", q: "Rohan" });
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("/api/v1/exports/members");
    expect(init.method).toBe("POST");
    expect(JSON.parse(String(init.body))).toEqual({ fmt: "csv", q: "Rohan" });
    expect(click).toHaveBeenCalled();
  });

  it("compact keeps false and 0, drops undefined, null and empty strings", () => {
    expect(compact({ a: "", b: null, c: undefined, d: false, e: 0, f: "x" })).toEqual({ d: false, e: 0, f: "x" });
  });

  it("list pages take status and flags from a link, but never search text", () => {
    window.history.replaceState(null, "", "/members?status=PENDING_APPROVAL&q=Asha&opc=Ravi");
    const { result } = renderHook(() => useListState("members-test", { q: "", status: "", opc: "" }));
    expect(result.current.filters).toEqual({ q: "", status: "PENDING_APPROVAL", opc: "" });
  });
});
