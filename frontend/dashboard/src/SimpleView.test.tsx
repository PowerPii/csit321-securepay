// v2 simple seller view (small-merchant revision, 17 Dec 2026): developer pages out of the
// menu until turned on, a Refund button on each paid payment, disputes in plain words.
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import type { Staff } from "./api/client";
import { menuFor } from "./components/Layout";
import { DISPUTE_EXPLAINED, timeLeft } from "./routes/Disputes";
import { canOfferRefund, isSimpleView } from "./simple";
import { expectAccessible } from "./a11y.testutil";

const json = (data: unknown, status = 200) =>
  new Response(JSON.stringify(data), { status, headers: { "Content-Type": "application/json" } });

function mockFetch(routes: Record<string, (body?: unknown) => Response>) {
  const calls: { key: string; body: unknown }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const key = `${init?.method ?? "GET"} ${url.replace(/^\/internal/, "").split("?")[0]}`;
    const body = init?.body ? JSON.parse(String(init.body)) : undefined;
    calls.push({ key, body });
    const reply = routes[key];
    if (!reply) throw new Error(`unexpected ${key}`);
    return reply(body);
  }));
  return calls;
}

const operator = (developer_tools?: boolean | null) => ({
  id: "stf_1", email: "ops@demoshop.sg", name: "Aisha Rahman", role: "merchant_operator",
  role_label: "Merchant operator", merchant: { id: "mer_1", name: "Demo Shop" }, developer_tools,
}) as Staff;
const admin = { id: "stf_9", email: "admin@securepay.sg", name: "Admin", role: "administrator",
  role_label: "Administrator", merchant: null, developer_tools: null } as Staff;

const row = (id: string, reference: string, status: string, refunded = 0) => ({
  id, reference, order_reference: null, merchant: { id: "mer_1", name: "Demo Shop" }, amount: 8990, currency: "SGD",
  status, refunded_amount: refunded, card: { brand: "visa", last4: "3456" }, risk: null, customer: null,
  outcome_reason: null, created_at: "2026-12-10T06:52:00Z",
});
const payments = {
  count: 3, page: 1, page_size: 20,
  data: [row("pay_1", "SP-PAID-0001", "captured"), row("pay_2", "SP-BACK-0002", "captured", 8990),
    row("pay_3", "SP-DECL-0003", "declined")],
  summary: { awaiting_capture: 0, unresolved: 0, blocked_today: 0, refunded_this_month: 8990, escalated: null },
};

beforeEach(() => { document.cookie = "csrftoken=tok123"; });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

function at(path: string) {
  window.history.pushState({}, "", `${import.meta.env.BASE_URL.replace(/\/$/, "")}${path}`);
  render(<App />);
}

const labels = (staff: Staff) => menuFor(staff).map((n) => n.label);

describe("simple seller view: menu", () => {
  it("leaves API keys, webhooks and issued cards out until developer tools are on", () => {
    const simple = labels(operator(false));
    expect(simple).toContain("Home");
    expect(simple).toContain("Payments");
    expect(simple).toContain("Balance and payouts");
    expect(simple).toContain("Disputes");
    for (const page of ["API keys", "Webhooks", "Issued cards"]) {
      expect(simple.some((l) => l.toLowerCase() === page.toLowerCase())).toBe(false);
    }
    expect(menuFor(operator(false)).some((n) => n.group === "Developers")).toBe(false);
  });

  it("puts the developer pages last, under Developers, once turned on", () => {
    const menu = menuFor(operator(true));
    const dev = menu.filter((n) => n.group === "Developers").map((n) => n.to);
    expect(dev).toEqual(["/api-keys", "/webhooks", "/api-requests", "/cards"]);
    expect(menu.slice(-4).map((n) => n.to)).toEqual(dev);
    expect(menu.map((n) => n.label)).toContain("Overview");
  });

  it("keeps the full menu for an older reply without the field", () => {
    expect(isSimpleView(operator(undefined))).toBe(false);
    expect(menuFor(operator(undefined)).some((n) => n.to === "/api-keys")).toBe(true);
  });

  it("leaves an administrator's menu as it was", () => {
    expect(isSimpleView(admin)).toBe(false);
    const menu = menuFor(admin);
    expect(menu.some((n) => n.group === "Developers")).toBe(false);
    expect(menu.some((n) => n.to === "/webhooks")).toBe(true);
  });

  it("turns developer tools on from the sidebar", async () => {
    const calls = mockFetch({
      "GET /me": () => json(operator(false)),
      "GET /alerts/unread": () => json({ unread: 0, latest_at: null }),
      "GET /payments": () => json(payments),
      "POST /me/developer-tools": () => json(operator(true)),
    });
    at("/payments");
    fireEvent.click(await screen.findByRole("button", { name: "Open menu" }));
    const nav = await screen.findByRole("navigation", { name: "Main" });
    expect(within(nav).queryByText("Webhooks")).toBeNull();
    const toggle = screen.getByRole("switch", { name: "Developer tools" }) as HTMLInputElement;
    expect(toggle.checked).toBe(false);
    fireEvent.click(toggle);
    await waitFor(() => expect(calls.some((c) => c.key === "POST /me/developer-tools")).toBe(true));
    expect(calls.find((c) => c.key === "POST /me/developer-tools")!.body).toEqual({ on: true });
    expect(await within(nav).findByText("Webhooks")).toBeTruthy();
    expect(within(nav).getByText("Developers")).toBeTruthy();
  });

  it("does not show the switch to an administrator", async () => {
    mockFetch({
      "GET /me": () => json(admin),
      "GET /alerts/unread": () => json({ unread: 0, latest_at: null }),
      "GET /security/alerts/open-count": () => json({ open: 0, latest_at: null }),
      "GET /payments": () => json(payments),
    });
    at("/payments");
    fireEvent.click(await screen.findByRole("button", { name: "Open menu" }));
    await screen.findByRole("navigation", { name: "Main" });
    expect(screen.queryByRole("switch", { name: "Developer tools" })).toBeNull();
  });
});

describe("simple seller view: refunds", () => {
  it("offers a refund only on a paid payment that has money left to refund", () => {
    expect(canOfferRefund({ status: "captured", amount: 100, refunded_amount: 0 })).toBe(true);
    expect(canOfferRefund({ status: "captured", amount: 100, refunded_amount: 40 })).toBe(true);
    expect(canOfferRefund({ status: "captured", amount: 100, refunded_amount: 100 })).toBe(false);
    expect(canOfferRefund({ status: "authorised", amount: 100, refunded_amount: 0 })).toBe(false);
    expect(canOfferRefund({ status: "declined", amount: 100, refunded_amount: 0 })).toBe(false);
  });

  it("puts a Refund button on the payments list that opens the refund screen", async () => {
    mockFetch({
      "GET /me": () => json(operator(false)),
      "GET /alerts/unread": () => json({ unread: 0, latest_at: null }),
      "GET /payments": () => json(payments),
      "GET /payments/pay_1": () => json({ error: { code: "not_found", message: "No such payment." } }, 404),
    });
    at("/payments");
    const refund = await screen.findByRole("button", { name: "Refund SP-PAID-0001" });
    expect(screen.queryByRole("button", { name: "Refund SP-BACK-0002" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Refund SP-DECL-0003" })).toBeNull();
    fireEvent.click(refund);
    await waitFor(() => expect(window.location.pathname).toMatch(/\/payments\/pay_1\/refund$/));
  });

  it("shows no Refund column with developer tools on", async () => {
    mockFetch({
      "GET /me": () => json(operator(true)),
      "GET /alerts/unread": () => json({ unread: 0, latest_at: null }),
      "GET /payments": () => json(payments),
    });
    at("/payments");
    expect(await screen.findByText("SP-PAID-0001")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Refund SP-PAID-0001" })).toBeNull();
  });

  it("keeps a developer page reachable by its address in the simple view", async () => {
    mockFetch({
      "GET /me": () => json(operator(false)),
      "GET /alerts/unread": () => json({ unread: 0, latest_at: null }),
      "GET /webhooks": () => json({ error: { code: "not_found", message: "x" } }, 404),
      "GET /merchant": () => json({ error: { code: "not_found", message: "x" } }, 404),
      "GET /webhooks/deliveries": () => json({ error: { code: "not_found", message: "x" } }, 404),
    });
    at("/webhooks");
    expect(await screen.findByRole("heading", { level: 1, name: /Webhooks/i })).toBeTruthy();
    expect(screen.queryByText(/don't have access/i)).toBeNull();
  });
});

describe("disputes in plain words", () => {
  const dispute = {
    id: "dp_1", object: "dispute", livemode: false, payment_id: "pay_1", payment_reference: "SP-3DMT-LETM",
    amount: 4590, currency: "SGD", fee: 1500, reason: "fraudulent", status: "needs_response", evidence: null,
    respond_by: new Date(Date.now() + 5 * 86_400_000 + 3_600_000).toISOString(),
    created_at: "2026-12-02T09:00:00Z", updated_at: "2026-12-02T09:00:00Z", closed_at: null,
    merchant_id: "mer_1", merchant_name: "Demo Shop",
  };

  it("says how long is left to answer", () => {
    const now = Date.parse("2026-12-17T00:00:00Z");
    expect(timeLeft("2026-12-22T01:00:00Z", now)).toBe("5 days left");
    expect(timeLeft("2026-12-18T01:00:00Z", now)).toBe("1 day left");
    expect(timeLeft("2026-12-17T05:00:00Z", now)).toBe("less than a day left");
    expect(timeLeft("2026-12-16T05:00:00Z", now)).toBe("the deadline has passed");
  });

  it("explains every reason and what proof helps", () => {
    for (const r of ["fraudulent", "product_not_received", "product_unacceptable", "other"] as const) {
      expect(DISPUTE_EXPLAINED[r].meaning.length).toBeGreaterThan(20);
      expect(DISPUTE_EXPLAINED[r].proof.length).toBeGreaterThan(20);
    }
  });

  it("explains what a dispute is, the reason, and the proof to send", async () => {
    mockFetch({
      "GET /me": () => json(operator(false)),
      "GET /alerts/unread": () => json({ unread: 0, latest_at: null }),
      "GET /disputes": () => json({ count: 1, page: 1, page_size: 25, needs_response: 1, data: [dispute] }),
      "GET /disputes/dp_1": () => json(dispute),
    });
    at("/disputes");
    expect(await screen.findByText(/A dispute means a shopper asked their bank to take a payment back/)).toBeTruthy();
    expect(await screen.findByText("5 days left")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Open dispute of SP-3DMT-LETM" }));
    expect(await screen.findByText(DISPUTE_EXPLAINED.fraudulent.meaning)).toBeTruthy();
    expect(screen.getByText(/\(5 days left\)/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Challenge" }));
    expect(screen.getByText(new RegExp(DISPUTE_EXPLAINED.fraudulent.proof.slice(0, 40)))).toBeTruthy();
  });
});

const overview = (recent: unknown[] = []) => ({
  today: { payments: 3, approved: 2, declined: 1, blocked: 0, verification_asked: 1, approved_volume: 17980, approval_rate: 0.67 },
  daily: [{ date: "2026-12-10", approved: 2, declined: 1, blocked: 0, volume: 17980 }],
  screening_7d: { allow: 2, verify: 1, block: 0, not_screened: 0 }, recent,
});
const noDisputes = { count: 0, page: 1, page_size: 1, needs_response: 0, data: [] };

describe("Home in the chosen mode", () => {
  afterEach(() => window.localStorage.clear());

  it("asks the gateway for the mode in the top bar and says which one it shows", async () => {
    const calls = mockFetch({
      "GET /me": () => json(operator(true)),
      "GET /alerts/unread": () => json({ unread: 0, latest_at: null }),
      "GET /overview": () => json(overview()),
      "GET /merchant": () => json({ error: { code: "not_found", message: "x" } }, 404),
      "GET /disputes": () => json(noDisputes),
    });
    at("/overview");
    const urls = () => vi.mocked(fetch).mock.calls.map((c) => String(c[0]));
    expect(await screen.findByText("Test mode. Demo Shop, Singapore time")).toBeTruthy();
    expect(calls.some((c) => c.key === "GET /overview")).toBe(true);
    await waitFor(() => expect(urls().some((u) => u.includes("/overview?mode=test"))).toBe(true));
    fireEvent.click(screen.getByRole("switch", { name: "Live mode" }));
    expect(await screen.findByText("Live mode. Demo Shop, Singapore time")).toBeTruthy();
    await waitFor(() => expect(urls().some((u) => u.includes("/overview?mode=live"))).toBe(true));
  });
});

describe("simple seller view: plain words", () => {
  afterEach(() => { window.localStorage.clear(); Reflect.deleteProperty(window, "matchMedia"); });

  it("shows Home in plain words, without fraud screening, and warns about a dispute to answer", async () => {
    mockFetch({
      "GET /me": () => json(operator(false)),
      "GET /alerts/unread": () => json({ unread: 0, latest_at: null }),
      "GET /overview": () => json(overview([row("pay_1", "SP-PAID-0001", "captured"), row("pay_3", "SP-DECL-0003", "declined")])),
      "GET /merchant": () => json({ error: { code: "not_found", message: "x" } }, 404),
      "GET /disputes": () => json({ ...noDisputes, needs_response: 1 }),
    });
    at("/overview");
    const table = await screen.findByRole("table", { name: "Latest payments" });
    expect(within(table).getByText("Paid")).toBeTruthy();
    expect(within(table).getByText("Failed")).toBeTruthy();
    expect(within(table).queryByText("Risk decision")).toBeNull();
    expect(screen.queryByRole("heading", { name: "Fraud screening" })).toBeNull();
    expect(screen.getByText("Money in today")).toBeTruthy();
    expect(await screen.findByText("1 dispute needs your answer before the deadline.")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Answer" }).getAttribute("href")).toMatch(/\/disputes$/);
    expect(screen.getByRole("region", { name: "Latest payments table, scrolls sideways" })).toBeTruthy();
    await expectAccessible();
  });

  it("lists payments in plain words, without the risk decision", async () => {
    mockFetch({
      "GET /me": () => json(operator(false)),
      "GET /alerts/unread": () => json({ unread: 0, latest_at: null }),
      "GET /payments": () => json(payments),
    });
    at("/payments");
    const table = await screen.findByRole("table", { name: "Payments" });
    expect(await within(table).findByText("Paid")).toBeTruthy();
    expect(within(table).getByText("Refunded")).toBeTruthy();
    expect(within(table).getByText("Failed")).toBeTruthy();
    expect(within(table).queryByText("Risk decision")).toBeNull();
    expect(screen.queryByRole("combobox", { name: "Risk decision" })).toBeNull();
    expect(screen.getByText("Approved, not charged yet")).toBeTruthy();
    await expectAccessible();
  });

  it("keeps the full view's words with developer tools on", async () => {
    mockFetch({
      "GET /me": () => json(operator(true)),
      "GET /alerts/unread": () => json({ unread: 0, latest_at: null }),
      "GET /payments": () => json(payments),
    });
    at("/payments");
    const table = await screen.findByRole("table", { name: "Payments" });
    expect(await within(table).findByText("Captured")).toBeTruthy();
    expect(within(table).getByText("Risk decision")).toBeTruthy();
  });

  it("says how to see a first payment when there are none yet", async () => {
    mockFetch({
      "GET /me": () => json(operator(false)),
      "GET /alerts/unread": () => json({ unread: 0, latest_at: null }),
      "GET /payments": () => json({ ...payments, count: 0, data: [] }),
    });
    at("/payments");
    expect(await screen.findByText("No payments yet in test mode. Make a payment link and pay it once to see it here."))
      .toBeTruthy();
    expect(screen.getByRole("link", { name: "Make a payment link" }).getAttribute("href")).toMatch(/\/payment-links$/);
    expect(screen.queryByRole("table", { name: "Payments" })).toBeNull();
  });

  it("still says no payments match when a filter is on", async () => {
    mockFetch({
      "GET /me": () => json(operator(false)),
      "GET /alerts/unread": () => json({ unread: 0, latest_at: null }),
      "GET /payments": () => json({ ...payments, count: 0, data: [] }),
    });
    at("/payments?status=captured");
    expect(await screen.findByText("No payments match these filters.")).toBeTruthy();
    expect(screen.queryByRole("link", { name: "Make a payment link" })).toBeNull();
  });

  it("shows payments as cards on a phone", async () => {
    // Narrower than the sm breakpoint: every max-width query matches, no min-width one does.
    Object.defineProperty(window, "matchMedia", { configurable: true, writable: true, value: (q: string) => ({
      matches: q.includes("max-width"), media: q, onchange: null, addListener: () => undefined,
      removeListener: () => undefined, addEventListener: () => undefined, removeEventListener: () => undefined,
      dispatchEvent: () => false,
    }) });
    mockFetch({
      "GET /me": () => json(operator(false)),
      "GET /alerts/unread": () => json({ unread: 0, latest_at: null }),
      "GET /payments": () => json(payments),
      "GET /payments/pay_1": () => json({ error: { code: "not_found", message: "No such payment." } }, 404),
    });
    at("/payments");
    const list = await screen.findByRole("list", { name: "Payments" });
    expect(screen.queryByRole("table", { name: "Payments" })).toBeNull();
    const cards = within(list).getAllByRole("listitem");
    expect(cards).toHaveLength(3);
    expect(within(cards[0]).getByText("S$ 89.90")).toBeTruthy();
    expect(within(cards[0]).getByText("Paid")).toBeTruthy();
    expect(within(cards[1]).getByText("Refunded")).toBeTruthy();
    expect(within(cards[1]).queryByRole("button", { name: /Refund/ })).toBeNull();
    await expectAccessible();
    fireEvent.click(within(cards[0]).getByRole("button", { name: "Refund SP-PAID-0001" }));
    await waitFor(() => expect(window.location.pathname).toMatch(/\/payments\/pay_1\/refund$/));
  });
});

describe("simple seller view: one payment", () => {
  const paid = {
    ...row("pay_9", "SP-QR00-0009", "captured"), card: null, payment_method: "paynow", order_reference: null,
    line_items: null, captured_amount: 8990, refundable_amount: 8990, refund_reserved_amount: 0, outcome: null,
    pending_operation: null, authorisation_expires_at: null, authorised_at: "2026-12-10T06:52:05Z",
    captured_at: "2026-12-10T06:52:06Z", cancelled_at: null, description: "Pandan chiffon cake", screening: null,
    screening_decision: null, verification: null, operations: [], refunds: [], webhooks: [],
    timeline: [{ at: "2026-12-10T06:52:06Z", action: "payment.captured", actor_type: "system", actor: null,
      target_type: "payment", target_id: "pay_9", details: {} }],
    correlation_id: "pay_9", trail: [],
    actions: { capture: false, cancel: false, refund: true, recheck: false, review: false },
  };

  it("shows the summary and history, with the technical details closed, and PayNow as the way it was paid", async () => {
    mockFetch({
      "GET /me": () => json(operator(false)),
      "GET /alerts/unread": () => json({ unread: 0, latest_at: null }),
      "GET /payments/pay_9": () => json(paid),
    });
    at("/payments/pay_9");
    expect(await screen.findByRole("heading", { level: 1, name: "S$ 89.90" })).toBeTruthy();
    expect(screen.getByText("Paid with")).toBeTruthy();
    expect(screen.getByText("PayNow")).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Status history" })).toBeTruthy();
    expect(screen.queryByText("Payment ID")).toBeNull();
    const technical = screen.getByRole("button", { name: "Technical details" });
    expect(technical.getAttribute("aria-expanded")).toBe("false");
    await expectAccessible();
    fireEvent.click(technical);
    expect(await screen.findByText("Payment ID")).toBeTruthy();
  });

  it("refunds the whole payment by default, back to the shopper's PayNow account", async () => {
    const calls = mockFetch({
      "GET /me": () => json(operator(false)),
      "GET /alerts/unread": () => json({ unread: 0, latest_at: null }),
      "GET /payments/pay_9": () => json(paid),
      "POST /payments/pay_9/refunds": () => json({ id: "rfd_1", reference: "RF-AAAA-BBBB", amount: 8990, status: "completed",
        reason: null, failure_reason: null, created_at: "2026-12-10T07:00:00Z", completed_at: "2026-12-10T07:00:01Z" }, 201),
    });
    at("/payments/pay_9/refund");
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(/The money goes back to the shopper's PayNow account\./)).toBeTruthy();
    expect(within(dialog).getByText("Paid")).toBeTruthy();
    expect(within(dialog).getByLabelText("Reason (optional, for your records)")).toBeTruthy();
    await expectAccessible();
    fireEvent.click(within(dialog).getByRole("button", { name: "Refund S$ 89.90" }));
    expect(await within(dialog).findByText(/Refunded S\$ 89.90/)).toBeTruthy();
    expect(calls.find((c) => c.key === "POST /payments/pay_9/refunds")!.body).toEqual({ amount: 8990 });
  });
});
