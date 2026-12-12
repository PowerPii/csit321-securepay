// Network health (v2 self-healing, docs/v2/SELF-HEALING.md).
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import { duration } from "./routes/Network";

const json = (data: unknown, status = 200) =>
  new Response(JSON.stringify(data), { status, headers: { "Content-Type": "application/json" } });

function mockFetch(routes: Record<string, () => Response>) {
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const key = `${init?.method ?? "GET"} ${url.replace(/^\/internal/, "").split("?")[0]}`;
    const reply = routes[key];
    if (!reply) throw new Error(`unexpected ${key}`);
    return reply();
  }));
}

const admin = { id: "stf_9", email: "admin@securepay.sg", name: "Admin", role: "administrator",
  role_label: "Administrator", merchant: null };
const analyst = { ...admin, id: "stf_2", role: "fraud_analyst", role_label: "Fraud analyst" };
const common = {
  "GET /alerts/unread": () => json({ unread: 0, latest_at: null }),
  "GET /security/alerts/open-count": () => json({ open: 0, latest_at: null }),
};

const incident = (status: string, extra = {}) => ({
  id: "inc_1", object: "network_incident", node: "issuer", status,
  started_at: "2026-12-12T10:00:00Z", recovered_at: null, resolved_at: null, down_seconds: 75,
  healed_in_seconds: null, peak_held: 4, stand_in_approvals: 3, held_follow_ups: 1,
  declined_unavailable: 2, payments_still_open: 0, ...extra,
});
const overview = (issuer: string, incidents: unknown[]) => ({
  object: "network_overview", checked_at: "2026-12-12T10:01:15Z", check_every_seconds: 10,
  nodes: { acquirer: { status: "up", held: 0, oldest_held_seconds: 0 },
    switch: { status: "up", held: 4, oldest_held_seconds: 70 }, issuer: { status: issuer } },
  stand_in_approvals_last_hour: 3, incidents,
});

const routing = (mode = "failover", extra = {}) => ({
  object: "routing_policy", mode, updated_at: null, stripe_configured: true, network_down: null,
  routed_to_stripe_last_24h: 2, by_reason: { failover_switch_down: 2 }, ...extra,
});

beforeEach(() => { document.cookie = "csrftoken=tok123"; });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

function at(path: string) {
  window.history.pushState({}, "", `${import.meta.env.BASE_URL.replace(/\/$/, "")}${path}`);
  render(<App />);
}

describe("network health", () => {
  it("shows a down bank, what is held for it, and the open incident", async () => {
    mockFetch({ ...common, "GET /me": () => json(admin),
      "GET /network": () => json(overview("down", [incident("open")])),
      "GET /routing": () => json(routing()) });
    at("/network");
    expect(await screen.findByRole("heading", { name: "Network health" })).toBeTruthy();
    expect(await screen.findByText("4 messages waiting to be delivered to it")).toBeTruthy();
    expect(screen.getByText(/SecurePay Bank: down for 1 min 15 s/)).toBeTruthy();
    const table = screen.getByRole("table", { name: "Network incidents" });
    expect(table.textContent).toContain("SecurePay Bank");
    expect(table.textContent).toContain("Down");
  });

  it("shows a healed outage with no warning", async () => {
    mockFetch({ ...common, "GET /me": () => json(admin),
      "GET /network": () => json(overview("up", [incident("resolved", {
        recovered_at: "2026-12-12T10:01:15Z", resolved_at: "2026-12-12T10:01:25Z", healed_in_seconds: 85 })])),
      "GET /routing": () => json(routing()) });
    at("/network");
    const table = await screen.findByRole("table", { name: "Network incidents" });
    expect(table.textContent).toContain("Healed");
    expect(table.textContent).toContain("1 min 25 s");
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("switches the routing policy to Stripe first", async () => {
    let sent: unknown = null;
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
      const key = `${init?.method ?? "GET"} ${url.replace(/^\/internal/, "").split("?")[0]}`;
      if (key === "GET /me") return json(admin);
      if (key === "GET /network") return json(overview("up", []));
      if (key === "GET /routing") return json(routing());
      if (key === "PUT /routing") { sent = JSON.parse(String(init?.body)); return json(routing("stripe")); }
      if (key in common) return common[key as keyof typeof common]();
      throw new Error(`unexpected ${key}`);
    }));
    at("/network");
    expect(await screen.findByText(/Sent to the Stripe sandbox in the last 24 hours/)).toBeTruthy();
    (await screen.findByRole("button", { name: "Stripe first" })).click();
    expect(await screen.findByText(/Every card the Stripe sandbox can take goes there/)).toBeTruthy();
    expect(sent).toEqual({ mode: "stripe" });
  });

  it("says when there is no Stripe key", async () => {
    mockFetch({ ...common, "GET /me": () => json(admin), "GET /network": () => json(overview("up", [])),
      "GET /routing": () => json(routing("failover", { stripe_configured: false })) });
    at("/network");
    expect(await screen.findByText(/has no test key on this server/)).toBeTruthy();
  });

  it("is for administrators only", async () => {
    mockFetch({ ...common, "GET /me": () => json(analyst) });
    at("/network");
    expect(await screen.findByRole("heading", { name: "Access denied" })).toBeTruthy();
  });

  it("formats durations", () => {
    expect([duration(null), duration(42), duration(125), duration(3725)]).toEqual(["–", "42 s", "2 min 5 s", "1 h 2 min"]);
  });
});
