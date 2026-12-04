// URS alternative flows on D3, D4 and D12 (v1.0.1): "Not authorised" filter (UC-29),
// invalid date range (UC-20), last known status (UC-29, UC-55) and audit no-results (UC-41).
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";

const json = (data: unknown, status = 200) =>
  new Response(JSON.stringify(data), { status, headers: { "Content-Type": "application/json" } });

function mockFetch(routes: Record<string, () => Response>) {
  const calls: { url: string; method: string }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const method = init?.method ?? "GET";
    calls.push({ url, method });
    const key = `${method} ${url.replace(/^\/internal/, "").split("?")[0]}`;
    const reply = routes[key];
    if (!reply) throw new Error(`unexpected ${key}`);
    return reply();
  }));
  return calls;
}

const operator = {
  id: "stf_1", email: "aisha@newshop.sg", name: "Aisha Rahman", role: "merchant_operator",
  role_label: "Merchant operator", merchant: { id: "mer_1", name: "New Shop", status: "active" },
};
const admin = { id: "stf_9", email: "admin@securepay.sg", name: "Admin", role: "administrator",
  role_label: "Administrator", merchant: null };

const row = {
  id: "pay_1", reference: "SP-7Q2K-91XD", order_reference: "ORD-1042", merchant: { id: "mer_1", name: "New Shop" },
  amount: 8990, currency: "SGD", status: "declined", refunded_amount: 0, card: null, risk: null, customer: null,
  outcome_reason: "insufficient_funds", created_at: "2026-11-18T04:00:00Z",
};
const payments = (data: unknown[]) => json({ count: data.length, page: 1, page_size: 20, data,
  summary: { awaiting_capture: 0, unresolved: 0, blocked_today: 0, refunded_this_month: 0, escalated: null } });

beforeEach(() => { document.cookie = "csrftoken=tok123"; });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

function at(path: string) {
  window.history.pushState({}, "", `${import.meta.env.BASE_URL.replace(/\/$/, "")}${path}`);
  render(<App />);
}

describe("payments list (D3)", () => {
  it("filters by Not authorised: blocked, declined and unresolved in one request (UC-29)", async () => {
    const calls = mockFetch({ "GET /me": () => json(operator), "GET /payments": () => payments([row]) });
    at("/payments?status=blocked,declined,unresolved");
    expect(await screen.findByText("ORD-1042")).toBeTruthy();
    expect(screen.getByText(/Not authorised \(blocked, declined, unresolved\)/)).toBeTruthy();
    const listCall = calls.find((c) => c.url.startsWith("/internal/payments"))!;
    expect(decodeURIComponent(listCall.url)).toContain("status=blocked,declined,unresolved");
  });

  it("asks for a valid range instead of searching when From is after To (UC-20)", async () => {
    const calls = mockFetch({ "GET /me": () => json(operator), "GET /payments": () => payments([row]) });
    at("/payments?from=2026-11-10&to=2026-11-01");
    expect(await screen.findByText(/The From date is after the To date/)).toBeTruthy();
    expect(screen.getByText("From must be on or before To. Correct the dates to search.")).toBeTruthy();
    expect(calls.filter((c) => c.url.startsWith("/internal/payments"))).toHaveLength(0);
    expect(screen.queryByText("ORD-1042")).toBeNull();
  });
});

describe("payment detail (D4)", () => {
  it("shows the last known status and its time when the payment cannot be loaded (UC-29, UC-55)", async () => {
    mockFetch({
      "GET /me": () => json(operator),
      "GET /payments": () => payments([row]),
      "GET /payments/pay_1": () => json({ error: { code: "server_error", message: "Something went wrong." } }, 503),
    });
    at("/payments");
    fireEvent.click(await screen.findByText("ORD-1042"));
    const known = await screen.findByText(/Last known status/, {}, { timeout: 8000 });
    expect(known.textContent).toMatch(/Declined/);
    expect(known.textContent).toMatch(/last updated/);
    expect(screen.queryByRole("button", { name: "Refund" })).toBeNull();
    expect(screen.getByRole("button", { name: "Try again" })).toBeTruthy();
  }, 15_000);
});

describe("audit log (D12)", () => {
  it("says so when no entries match (UC-41)", async () => {
    mockFetch({
      "GET /me": () => json(admin),
      "GET /alerts/unread": () => json({ unread: 0, latest_at: null }),
      "GET /audit": () => json({ count: 0, page: 1, page_size: 50, data: [] }),
    });
    at("/audit?action=nothing.matches");
    const table = await screen.findByRole("table", { name: "Audit log" });
    await waitFor(() => expect(within(table).getByText("No audit entries match these filters.")).toBeTruthy());
  });
});
