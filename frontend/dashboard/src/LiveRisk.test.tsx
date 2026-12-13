// Live risk page (v2 streaming risk, docs/v2/STREAMING-RISK.md).
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import { expectAccessible } from "./a11y.testutil";
import { ruleText } from "./routes/LiveRisk";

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

const analyst = { id: "stf_2", email: "priya@securepay.test", name: "Priya Nair", role: "fraud_analyst",
  role_label: "Fraud analyst", merchant: null };
const operator = { ...analyst, id: "stf_1", role: "merchant_operator", role_label: "Merchant operator",
  merchant: { id: "mer_1", name: "Demo Shop", status: "active" } };

const rule = { code: "ip_failed_burst", kind: "ip", metric: "failed", window_minutes: 10, threshold: 5,
  action: "verify", hold_minutes: 60, min_rate: null, baseline_multiple: null };
const signal = {
  id: "sig_1", rule: "ip_failed_burst", kind: "ip", display: "network #a1b2c3d4", merchant_id: null, livemode: false,
  action: "verify", status: "open", value: 6, threshold: 5, detail: "6 failed payments from one network in 10 minutes",
  times_fired: 2, opened_at: "2026-12-13T02:00:00Z", last_fired_at: "2026-12-13T02:01:00Z",
  expires_at: "2026-12-13T03:01:00Z", cleared_at: null, cleared_by: null,
};
const overview = (signals: unknown[]) => ({
  object: "stream_overview", livemode: false, open: signals.length,
  processor: { last_event_id: 99, processed: 1234, updated_at: "2026-12-13T02:01:00Z", behind: 0, lag_seconds: 2 },
  rules: [rule], signals,
});

beforeEach(() => { document.cookie = "csrftoken=tok123"; });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); window.localStorage.clear(); });

function at(path: string) {
  window.history.pushState({}, "", `${import.meta.env.BASE_URL.replace(/\/$/, "")}${path}`);
  render(<App />);
}

describe("Live risk", () => {
  it("describes a rule in words", () => {
    expect(ruleText(rule as never)).toBe("5 or more failed in 10 min");
    expect(ruleText({ ...rule, metric: "refunds", window_minutes: 60, baseline_multiple: 3 } as never))
      .toBe("5 or more refunds in 1 h, 3x the shop's usual rate");
  });

  it("shows open signals and clears one", async () => {
    let cleared = false;
    const calls = mockFetch({
      "GET /me": () => json(analyst),
      "GET /alerts/unread": () => json({ unread: 0 }),
      "GET /fraud/stream": () => json(overview(cleared ? [{ ...signal, status: "cleared" }] : [signal])),
      "POST /fraud/stream/signals/sig_1/clear": () => { cleared = true; return json({ ...signal, status: "cleared" }); },
    });
    at("/live-risk");
    const table = await screen.findByRole("table", { name: "Signals" });
    expect(within(table).getByText("6 failed payments from one network in 10 minutes")).toBeTruthy();
    expect(within(table).getByText("Fired 2 times")).toBeTruthy();
    expect(screen.getByText(/1 open signal:/)).toBeTruthy();
    await expectAccessible();
    fireEvent.click(within(table).getByRole("button", { name: "Clear Failed-payment burst from one network, network #a1b2c3d4" }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST")).toBe(true));
    expect(await within(await screen.findByRole("table", { name: "Signals" })).findByText("Cleared")).toBeTruthy();
  });

  it("is not offered to merchant operators", async () => {
    mockFetch({
      "GET /me": () => json(operator),
      "GET /payments": () => json({ count: 0, page: 1, page_size: 25, data: [],
        summary: { awaiting_capture: 0, unresolved: 0, blocked_today: 0 } }),
    });
    at("/live-risk");
    expect(await screen.findByText("Access denied")).toBeTruthy();
    expect(screen.queryByRole("link", { name: "Live risk" })).toBeNull();
  });
});
