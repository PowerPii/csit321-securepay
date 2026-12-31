// Take payment page (v2 small-merchant revision, docs/v2/TAKE-PAYMENT.md).
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import { expectAccessible } from "./a11y.testutil";
import { pressKey } from "./routes/TakePayment";

const json = (data: unknown, status = 200) =>
  new Response(JSON.stringify(data), { status, headers: { "Content-Type": "application/json" } });

function mockFetch(routes: Record<string, () => Response>) {
  const calls: { key: string; body: unknown; headers: Record<string, string> }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const key = `${init?.method ?? "GET"} ${url.replace(/^\/internal/, "").split("?")[0]}`;
    calls.push({ key, body: init?.body ? JSON.parse(String(init.body)) : null,
      headers: (init?.headers ?? {}) as Record<string, string> });
    const reply = routes[key];
    if (!reply) throw new Error(`unexpected ${key}`);
    return reply();
  }));
  return calls;
}

const person = (role: string) => ({ id: "stf_3", email: "x@securepay.test", name: "Sam Tan", role, role_label: role,
  merchant: role === "merchant_operator" ? { id: "mer_1", name: "Demo Shop" } : null });
const base = {
  "GET /me": () => json(person("merchant_operator")),
  "GET /alerts/unread": () => json({ unread: 0, latest_at: null }),
};
const ID = "plink_7Hq2Lw9XcV4bN8mK3pR6tY1z";
const waiting = {
  id: ID, object: "counter_sale", livemode: false, amount: 1250, currency: "SGD", note: "2 kaya toast sets",
  status: "waiting", created_at: "2026-12-31T03:10:00Z", expires_at: "2026-12-31T03:25:00Z",
  url: "https://localhost:8443/pay/l/Ab3dE5gH7jK9", qr_svg: "data:image/svg+xml;charset=utf-8,%3Csvg%3E%3C%2Fsvg%3E",
  last_attempt_failed: false, payment: null,
};
const noCode = { url: null, qr_svg: null };
const paid = { ...waiting, ...noCode, status: "paid", payment: { id: "pay_1", reference: "SP-7K2M-9QXA" } };
const error = (code: string, message: string) => json({ error: { code, message } }, 409);

beforeEach(() => { document.cookie = "csrftoken=tok123"; });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

function at(path: string) {
  window.history.pushState({}, "", `${import.meta.env.BASE_URL.replace(/\/$/, "")}${path}`);
  render(<App />);
}
const press = (...keys: string[]) => keys.forEach((k) => fireEvent.click(screen.getByRole("button", { name: k })));
const amount = () => screen.getByLabelText<HTMLInputElement>("Amount (S$)");

describe("take payment", () => {
  it("goes from an amount to a QR code to Paid by itself", async () => {
    let now: object = waiting;
    const calls = mockFetch({
      ...base, "POST /counter-sales": () => json(waiting, 201), [`GET /counter-sales/${ID}`]: () => json(now),
    });
    at("/take-payment");
    await screen.findByRole("heading", { name: "Take payment" });
    press("1", "2", "5", "0");
    expect(amount().value).toBe("S$ 12.50");
    fireEvent.change(screen.getByLabelText(/What it's for/), { target: { value: " 2 kaya toast sets " } });
    await expectAccessible();
    fireEvent.click(screen.getByRole("button", { name: "Show QR code" }));
    expect((await screen.findByRole("img", { name: "QR code to pay S$ 12.50" })).getAttribute("src")).toBe(waiting.qr_svg);
    const sent = calls.find((c) => c.key === "POST /counter-sales")!;
    expect(sent.body).toEqual({ amount: 1250, note: "2 kaya toast sets", mode: "test" });
    expect(sent.headers["Idempotency-Key"]).toMatch(/^dash-sale-/);
    expect(window.location.search).toBe(`?sale=${ID}`);
    await expectAccessible();

    now = { ...waiting, ...noCode, status: "paying" };
    expect(await screen.findByText("Shopper is paying", {}, { timeout: 4000 })).toBeTruthy();
    expect(screen.queryByRole("img", { name: /QR code/ })).toBeNull();
    now = paid;
    expect(await screen.findByRole("heading", { name: "Paid" }, { timeout: 4000 })).toBeTruthy();
    expect(screen.getByText("Reference SP-7K2M-9QXA")).toBeTruthy();
    expect(screen.getByRole("link", { name: "See payment or refund" }).getAttribute("href")).toMatch(/\/payments\/pay_1$/);
    await expectAccessible();
    fireEvent.click(screen.getByRole("button", { name: "New sale" }));
    expect((await screen.findByLabelText<HTMLInputElement>("Amount (S$)")).value).toBe("S$ 0.00");
  }, 15_000);

  it("takes digits from a real keyboard, and refuses an amount that is too small", async () => {
    const calls = mockFetch(base);
    at("/take-payment");
    await screen.findByLabelText("Amount (S$)");
    fireEvent.keyDown(amount(), { key: "4" });
    fireEvent.keyDown(amount(), { key: "9" });
    fireEvent.click(screen.getByRole("button", { name: "Show QR code" }));
    expect(await screen.findByText("S$ 0.50 to S$ 10,000.00")).toBeTruthy();
    fireEvent.keyDown(amount(), { key: "Backspace" });
    expect(amount().value).toBe("S$ 0.04");
    fireEvent.change(amount(), { target: { value: "18.90" } });
    expect(amount().value).toBe("S$ 18.90");
    expect(calls.some((c) => c.key === "POST /counter-sales")).toBe(false);
  });

  it("retries the same sale with the same key, and a changed one with a new key", async () => {
    const calls = mockFetch({ ...base, "POST /counter-sales": () => error("x", "Try again.") });
    at("/take-payment");
    await screen.findByLabelText("Amount (S$)");
    press("5", "00");
    const show = () => fireEvent.click(screen.getByRole("button", { name: "Show QR code" }));
    show();
    await screen.findByText("Try again.");
    show();
    await waitFor(() => expect(calls.filter((c) => c.key === "POST /counter-sales")).toHaveLength(2));
    await screen.findByText("Try again.");
    press("0");
    show();
    await waitFor(() => expect(calls.filter((c) => c.key === "POST /counter-sales")).toHaveLength(3));
    const [a, b, c] = calls.filter((x) => x.key === "POST /counter-sales").map((x) => x.headers["Idempotency-Key"]);
    expect(a).toBe(b);
    expect(c).not.toBe(a);
  });

  it("comes back to the same sale after a reload, and cancels it", async () => {
    mockFetch({
      ...base, [`GET /counter-sales/${ID}`]: () => json({ ...waiting, last_attempt_failed: true }),
      [`POST /counter-sales/${ID}/cancel`]: () => json({ ...waiting, ...noCode, status: "cancelled" }),
    });
    at(`/take-payment?sale=${ID}`);
    expect(await screen.findByText(/The last try didn't go through/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Cancel sale" }));
    expect(await screen.findByRole("heading", { name: "Sale cancelled" })).toBeTruthy();
  });

  it("shows the payment when Cancel came too late", async () => {
    let now: object = waiting;
    mockFetch({
      ...base, [`GET /counter-sales/${ID}`]: () => json(now),
      [`POST /counter-sales/${ID}/cancel`]: () => { now = paid; return error("counter_sale_paid", "This sale is already paid."); },
    });
    at(`/take-payment?sale=${ID}`);
    fireEvent.click(await screen.findByRole("button", { name: "Cancel sale" }));
    expect(await screen.findByRole("heading", { name: "Paid" })).toBeTruthy();
  });

  it("never says Paid while the bank has not answered", async () => {
    mockFetch({ ...base, [`GET /counter-sales/${ID}`]: () => json({ ...waiting, ...noCode, status: "checking" }) });
    at(`/take-payment?sale=${ID}`);
    expect(await screen.findByText(/Don't hand anything over/)).toBeTruthy();
    expect(screen.queryByRole("heading", { name: "Paid" })).toBeNull();
    expect(screen.getByRole<HTMLButtonElement>("button", { name: "Cancel sale" }).disabled).toBe(true);
  });

  it("is only for merchant operators", async () => {
    mockFetch({ ...base, "GET /me": () => json(person("administrator")) });
    at("/take-payment");
    expect(await screen.findByText("Access denied")).toBeTruthy();
  });

  it("fills digits from the right and stops at the limit", () => {
    expect(pressKey(125, "0")).toBe(1250);
    expect(pressKey(1250, "back")).toBe(125);
    expect(pressKey(999_999, "9")).toBe(999_999);
    expect(pressKey(10_000, "00")).toBe(1_000_000);
  });
});
