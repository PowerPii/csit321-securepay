// v2 seller upgrade (24 Dec 2026): Sales, Customers, payments CSV, API requests and quick jump.
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import { expectAccessible } from "./a11y.testutil";
import type { Sales, Staff } from "./api/client";
import { commandsFor } from "./components/CommandPalette";
import { menuFor } from "./components/Layout";
import { objectLink } from "./routes/ApiRequests";
import { loyalty } from "./routes/Customers";
import { busiest, highlights, hourLabel } from "./routes/Sales";

const json = (data: unknown, status = 200) =>
  new Response(JSON.stringify(data), { status, headers: { "Content-Type": "application/json" } });

function mockFetch(routes: Record<string, () => Response>) {
  const urls: string[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    urls.push(url);
    const key = `${init?.method ?? "GET"} ${url.replace(/^\/internal/, "").split("?")[0]}`;
    const reply = routes[key];
    if (!reply) throw new Error(`unexpected ${key}`);
    return reply();
  }));
  return urls;
}

const person = (role: string, extra: Partial<Staff> = {}) => ({
  id: "stf_3", email: "x@securepay.test", name: "Sam Tan", role, role_label: role,
  merchant: role === "merchant_operator" ? { id: "mer_1", name: "Kopi Corner" } : null, developer_tools: true, ...extra,
});
const operator = {
  "GET /me": () => json(person("merchant_operator")),
  "GET /alerts/unread": () => json({ unread: 0, latest_at: null }),
  "GET /disputes": () => json({ count: 0, page: 1, page_size: 25, data: [] }),
};

const hours = Array.from({ length: 7 }, () => Array(24).fill(0) as number[]);
hours[5][20] = 4; // Saturday 8 pm
hours[0][9] = 1;
const sales: Sales = {
  range: "30d", days: 30, from: "2026-11-25",
  totals: { orders: 5, revenue: 12500, refunded: 500, refunds: 1, net: 12000, average_order: 2500, customers: 4,
    repeat_customers: 1, repeat_rate: 0.25, refund_rate: 0.04 },
  previous: { orders: 4, revenue: 10000, refunded: 0, refunds: 0, net: 10000, average_order: 2500, customers: 3 },
  change: { revenue: 0.25, orders: 0.25, average_order: 0, customers: 0.3333, net: 0.2 },
  daily: Array.from({ length: 30 }, (_, i) => ({ date: `2026-12-${String((i % 28) + 1).padStart(2, "0")}`, orders: i === 29 ? 5 : 0, revenue: i === 29 ? 12500 : 0 })),
  best_day: { date: "2026-12-24", orders: 5, revenue: 12500 },
  methods: [{ method: "card", orders: 3, revenue: 7500 }, { method: "saved_card", orders: 0, revenue: 0 }, { method: "paynow", orders: 2, revenue: 5000 }],
  hours,
  top_items: [{ name: "Kaya toast set", quantity: 6, revenue: 5400, orders: 3 }, { name: "Kopi O", quantity: 4, revenue: 720, orders: 2 }],
  items_limited: false,
  funnel: { started: 8, submitted: 6, paid: 5, abandoned: 2, declined: 1, conversion: 0.625 },
};

beforeEach(() => { document.cookie = "csrftoken=tok123"; });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

function at(path: string) {
  window.history.pushState({}, "", `${import.meta.env.BASE_URL.replace(/\/$/, "")}${path}`);
  render(<App />);
}

describe("sales helpers", () => {
  it("names the busiest hour and writes plain highlights", () => {
    expect(hourLabel(0)).toBe("12 am");
    expect(hourLabel(20)).toBe("8 pm");
    expect(busiest(hours)).toEqual({ day: "Saturday", from: "8 pm", to: "9 pm", orders: 4 });
    expect(busiest(Array.from({ length: 7 }, () => Array(24).fill(0)))).toBeNull();
    const notes = highlights(sales);
    expect(notes).toContain("Sales are up 25% on the 30 days before.");
    expect(notes.some((n) => n.startsWith("Kaya toast set is your best seller"))).toBe(true);
    expect(notes).toContain("Shoppers buy most on Saturdays between 8 pm and 9 pm.");
    expect(notes.some((n) => n.includes("2 checkouts were opened but not paid"))).toBe(true);
    expect(highlights({ ...sales, totals: { ...sales.totals, orders: 0 } })).toEqual([]);
  });
});

describe("sales page", () => {
  it("shows totals, best sellers, how shoppers pay and the checkout funnel", async () => {
    const urls = mockFetch({ ...operator, "GET /sales": () => json(sales) });
    at("/sales");
    expect((await screen.findAllByText("S$ 125.00")).length).toBeGreaterThan(0);
    expect(screen.getByText("At a glance")).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Best sellers" })).toBeTruthy();
    expect(screen.getByText("Kaya toast set")).toBeTruthy();
    expect(screen.getByText(/62.5%|63% of checkouts were paid/)).toBeTruthy();
    expect(screen.getByText("PayNow")).toBeTruthy();
    expect(screen.getAllByText(/Up 25% on the period before/).length).toBeGreaterThan(0);
    expect(urls.some((u) => u.includes("/internal/sales?mode=test&range=30d"))).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "7 days" }));
    await vi.waitFor(() => expect(urls.some((u) => u.includes("range=7d"))).toBe(true));
    await expectAccessible();
  });

  it("is in the operator's menu, after Home", () => {
    const labels = menuFor(person("merchant_operator", { developer_tools: false }) as Staff).map((n) => n.label);
    expect(labels.slice(0, 4)).toEqual(["Home", "Sales", "Payments", "Customers"]);
    const analyst = menuFor(person("fraud_analyst") as Staff).map((n) => n.to);
    expect(analyst).not.toContain("/sales");
    expect(analyst).not.toContain("/customers");
  });
});

describe("customers", () => {
  const alex = { id: "cus_0123456789abcdefABCD", email: "a•••@example.com", orders: 3, spent: 9000, refunded: 0, disputes: 0,
    average_order: 3000, first_paid_at: "2026-12-01T02:00:00Z", last_paid_at: "2026-12-23T12:00:00Z" };

  it("lists customers, masked, and opens one with their payments", async () => {
    mockFetch({
      ...operator,
      "GET /customers": () => json({ count: 1, page: 1, page_size: 25, data: [alex], summary: { customers: 1, returning: 1 } }),
      [`GET /customers/${alex.id}`]: () => json({ ...alex, payments: [{
        id: "pay_1", reference: "SP-AAAA-BBBB", order_reference: "ORD-1", merchant: { id: "mer_1", name: "Kopi Corner" },
        amount: 3000, currency: "SGD", status: "captured", refunded_amount: 0, card: { brand: "visa", last4: "4242" },
        payment_method: "card", risk: null, customer: "a•••@example.com", outcome_reason: null, created_at: "2026-12-23T12:00:00Z",
      }] }),
    });
    at("/customers");
    expect(await screen.findByText("a•••@example.com")).toBeTruthy();
    expect(screen.getByText("Regular")).toBeTruthy();
    await expectAccessible();
    fireEvent.click(screen.getByRole("button", { name: "a•••@example.com" }));
    expect(await screen.findByRole("heading", { name: "Their payments" })).toBeTruthy();
    expect(screen.getByText("SP-AAAA-BBBB")).toBeTruthy();
    expect(screen.getByText("Visa •••• 4242")).toBeTruthy();
  });

  it("labels loyalty", () => {
    expect([1, 2, 3, 9].map(loyalty)).toEqual(["New", "Returning", "Regular", "Regular"]);
  });
});

describe("payments CSV", () => {
  it("links to the export with the list's filters", async () => {
    mockFetch({ ...operator, "GET /payments": () => json({ count: 0, page: 1, page_size: 20, data: [],
      summary: { awaiting_capture: 0, unresolved: 0, blocked_today: 0, refunded_this_month: 0, escalated: null } }) });
    at("/payments?status=captured&page=2");
    const link = await screen.findByRole("link", { name: "Export CSV" });
    const href = link.getAttribute("href")!;
    expect(href.startsWith("/internal/payments/export.csv?")).toBe(true);
    expect(href).toContain("status=captured");
    expect(href).toContain("mode=test");
    expect(href).not.toContain("page=");
  });
});

describe("API requests", () => {
  it("shows calls with their request ID and opens the details", async () => {
    const row = { id: "req_7Hq2Lw9XcV4bN8mK3pR6tY1z", livemode: false, method: "POST", path: "/v1/payments/pay_abc123/capture",
      status: 409, duration_ms: 38, error_code: "invalid_state", idempotency_key: "order-1042-capture", replayed: false,
      key_hint: "sp_test_ab12", user_agent: "securepaysg-node/0.2.0", created_at: "2026-12-24T03:00:00Z" };
    mockFetch({ ...operator, "GET /api-requests": () => json({ count: 1, page: 1, page_size: 50, data: [row],
      summary: { requests_24h: 10, errors_24h: 1, server_errors_24h: 0, error_rate_24h: 0.1, p50_ms: 22, p95_ms: 80, retention_days: 30 } }) });
    at("/api-requests");
    expect(await screen.findByText("/v1/payments/pay_abc123/capture")).toBeTruthy();
    expect(screen.getByText("1 (10%)")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /Show details of POST/ }));
    expect(await screen.findByText(row.id)).toBeTruthy();
    expect(screen.getByText("order-1042-capture")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Open payment" }).getAttribute("href")).toContain("/payments/pay_abc123");
    await expectAccessible();
  });

  it("links a payment path to its page", () => {
    expect(objectLink("/v1/payments/pay_X1/refunds")).toBe("/payments/pay_X1");
    expect(objectLink("/v1/balance")).toBeNull();
  });

  it("is a developer page and personal sellers do not get it", () => {
    const simple = menuFor(person("merchant_operator", { developer_tools: false }) as Staff).map((n) => n.to);
    expect(simple).not.toContain("/api-requests");
    const dev = menuFor(person("merchant_operator") as Staff);
    expect(dev.find((n) => n.to === "/api-requests")?.group).toBe("Developers");
    const personal = menuFor(person("merchant_operator", {
      merchant: { id: "mer_1", name: "Auntie Lim", seller_type: "personal" } }) as Staff).map((n) => n.to);
    expect(personal).not.toContain("/api-requests");
  });
});

describe("quick jump", () => {
  const menu = menuFor(person("merchant_operator") as Staff);

  it("finds pages by any word and puts a typed reference first", () => {
    expect(commandsFor("pay", menu).map((c) => c.label)).toEqual(expect.arrayContaining(["Payments", "Payment links", "Balance"].slice(0, 2)));
    expect(commandsFor("sp-7kq4-m2xd", menu)[0]).toMatchObject({ id: "search", to: "/payments?q=sp-7kq4-m2xd" });
    expect(commandsFor("jane@example.com", menu)[0].id).toBe("search");
    expect(commandsFor("customers", menu)[0].to).toBe("/customers");
    const analyst = commandsFor("", menuFor(person("fraud_analyst") as Staff)).map((c) => c.to);
    expect(analyst).not.toContain("/payment-links");
  });

  it("opens with Ctrl+K and goes to the chosen page", async () => {
    mockFetch({ ...operator, "GET /overview": () => json({ today: { payments: 0, approved: 0, declined: 0, blocked: 0,
      verification_asked: 0, approved_volume: 0, approval_rate: null }, daily: [], screening_7d: { allow: 0, verify: 0, block: 0, not_screened: 0 }, recent: [] }),
    "GET /merchant/checklist": () => json({ steps: [], done: true }),
    "GET /customers": () => json({ count: 0, page: 1, page_size: 25, data: [], summary: { customers: 0, returning: 0 } }) });
    at("/overview");
    await screen.findByRole("heading", { name: "Overview" });
    fireEvent.keyDown(window, { key: "k", ctrlKey: true });
    const box = await screen.findByRole("combobox", { name: "Go to" });
    fireEvent.change(box, { target: { value: "custom" } });
    const list = screen.getByRole("listbox");
    expect(within(list).getAllByRole("option")[0].textContent).toContain("Customers");
    fireEvent.keyDown(box, { key: "Enter" });
    expect(await screen.findByRole("heading", { name: "Customers" })).toBeTruthy();
  });
});
