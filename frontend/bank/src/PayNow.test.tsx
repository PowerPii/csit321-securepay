// v2 simulated PayNow: the bank's "Pay by PayNow" page (docs/v2/PAYNOW.md).
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import { parseRequestId } from "./PayNow";

const ID = "pnr_AAAAAAAAAAAAAAAAAAAAAAAA";
const account = {
  account_id: "acct_x", name: "Ana Tan", email: "ana@example.com", account_number: "123456781234",
  balance: 10000, pending: 0, available: 10000, transactions: [], messages: [],
  card: { brand: "visa", type: "debit", last4: "4242", expiry_month: 12, expiry_year: 2030 },
};
const open = {
  object: "paynow_request", request_id: ID, shop: "Kopi Corner", reference: "SP-ABC123",
  amount: 4590, currency: "SGD", status: "open", expires_at: "2026-12-17T12:30:00Z",
  paid_at: null, paid_by_you: false,
};
const paid = { ...open, status: "paid", paid_at: "2026-12-17T12:05:00Z", paid_by_you: true };
const reply = (status: number, body?: object) =>
  Promise.resolve(new Response(body ? JSON.stringify(body) : null, { status }));

beforeEach(() => {
  vi.stubGlobal("fetch", vi.fn());
  Object.defineProperty(window, "location", {
    configurable: true,
    value: { pathname: "/paynow", hash: `#${ID}`, host: "bank.example.test", assign: vi.fn() },
  });
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

function route(handlers: Record<string, () => Promise<Response>>) {
  vi.mocked(fetch).mockImplementation(((url: string, init?: RequestInit) => {
    const key = `${init?.method ?? "GET"} ${url}`;
    const h = handlers[key];
    if (!h) throw new Error(`unexpected ${key}`);
    return h();
  }) as typeof fetch);
}

describe("pay by PayNow", () => {
  it("reads only a PayNow request id from the link", () => {
    expect(parseRequestId(`#${ID}`)).toBe(ID);
    expect(parseRequestId("#pnr_short")).toBeNull();
    expect(parseRequestId("#https://evil.example")).toBeNull();
  });

  it("shows the shop and amount, then pays once from the account", async () => {
    route({
      "GET /api/account": () => reply(200, account),
      [`GET /api/paynow/${ID}`]: () => reply(200, open),
      [`POST /api/paynow/${ID}/pay`]: () => reply(200, { paynow: paid, account: { ...account, balance: 5410, available: 5410 } }),
    });
    render(<App />);
    expect(await screen.findByText("Kopi Corner")).toBeTruthy();
    expect(screen.queryByText(/Simulated PayNow|sandbox/i)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Pay S$45.90" }));
    expect(await screen.findByText(/it shows the payment within a few seconds/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Pay S\$/ })).toBeNull();
    const payCall = vi.mocked(fetch).mock.calls.find(([u]) => u === `/api/paynow/${ID}/pay`);
    expect((payCall?.[1] as RequestInit).body).toBe("{}");
  });

  it("offers a way back to the shop after paying, and says where to go if the tab stays open", async () => {
    const close = vi.spyOn(window, "close").mockImplementation(() => undefined);
    try {
      route({
        "GET /api/account": () => reply(200, account),
        [`GET /api/paynow/${ID}`]: () => reply(200, open),
        [`POST /api/paynow/${ID}/pay`]: () => reply(200, { paynow: paid, account: { ...account, balance: 5410, available: 5410 } }),
      });
      render(<App />);
      fireEvent.click(await screen.findByRole("button", { name: "Pay S$45.90" }));
      fireEvent.click(await screen.findByRole("button", { name: "Back to the shop" }));
      expect(close).toHaveBeenCalled();
      expect(await screen.findByText(/Switch back to the shop's checkout tab/)).toBeTruthy();
      expect(screen.queryByText(/sandbox|pretend|test mode/i)).toBeNull();
    } finally {
      close.mockRestore();
    }
  });

  it("asks a signed-out shopper to sign in first, showing what they will pay", async () => {
    route({
      "GET /api/account": () => reply(401, { error: { code: "not_signed_in", message: "Sign in." } }),
      [`GET /api/paynow/${ID}`]: () => reply(200, open),
    });
    render(<App />);
    expect(await screen.findByText("Sign in to your Kopi Bank account to pay this.")).toBeTruthy();
    expect(screen.getByText("S$45.90")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Pay S\$/ })).toBeNull();
  });

  it("says so when the bank refuses, for example not enough money", async () => {
    route({
      "GET /api/account": () => reply(200, { ...account, available: 100 }),
      [`GET /api/paynow/${ID}`]: () => reply(200, open),
      [`POST /api/paynow/${ID}/pay`]: () =>
        reply(400, { error: { code: "insufficient_funds", message: "Not enough money in this account." } }),
    });
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "Pay S$45.90" }));
    expect(await screen.findByRole("alert")).toBeTruthy();
    expect(screen.getByText("Not enough money in this account.")).toBeTruthy();
  });

  it("does not offer to pay a code that has ended", async () => {
    route({
      "GET /api/account": () => reply(200, account),
      [`GET /api/paynow/${ID}`]: () => reply(200, { ...open, status: "expired" }),
    });
    render(<App />);
    expect(await screen.findByText(/no longer open, so nothing was paid/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Pay S\$/ })).toBeNull();
  });
});
