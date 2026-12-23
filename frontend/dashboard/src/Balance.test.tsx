// Balance page (v2 ledger): merchant balances, entries, payouts; the administrator's books.
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import { expectAccessible } from "./a11y.testutil";
import { rulesText } from "./routes/Balance";

const json = (data: unknown, status = 200) =>
  new Response(JSON.stringify(data), { status, headers: { "Content-Type": "application/json" } });

function mockFetch(routes: Record<string, (body?: unknown) => Response>) {
  const calls: { url: string; method: string; body?: unknown; headers: Record<string, string> }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const method = init?.method ?? "GET";
    const body = init?.body ? JSON.parse(String(init.body)) : undefined;
    calls.push({ url, method, body, headers: (init?.headers ?? {}) as Record<string, string> });
    const key = `${method} ${url.replace(/^\/internal/, "").split("?")[0]}`;
    const reply = routes[key];
    if (!reply) throw new Error(`unexpected ${key}`);
    return reply(body);
  }));
  return calls;
}

const operator = {
  id: "stf_1", email: "aisha@voltco.sg", name: "Aisha Rahman", role: "merchant_operator",
  role_label: "Merchant operator", merchant: { id: "mer_1", name: "Volt & Co.", status: "active" },
};
const kopi = { bank: "Kopi Bank", account_name: "Volt & Co. Pte. Ltd.", account_last4: "4821", verified: true,
  verified_at: "2026-12-17T10:00:00Z" };
const ownMerchant = (payout_account: unknown = kopi) => ({
  id: "mer_1", name: "Volt & Co.", status: "active", registration_number: "202612345K", webhook_url: null,
  webhook_url_approved: false, api_key: null, can_generate_key: false, seller_type: "business", live_status: "approved",
  identity: null, payout_account, pending_request: null, limits: null,
});
const admin = { id: "stf_9", email: "admin@securepay.sg", name: "Admin", role: "administrator",
  role_label: "Administrator", merchant: null };
const analyst = { id: "stf_5", email: "an@securepay.sg", name: "Analyst", role: "fraud_analyst",
  role_label: "Fraud analyst", merchant: null };

const rules = { fee_percent_bps: 290, fee_fixed: 30, reserve_bps: 1000, reserve_hold_days: 7, payout_minimum: 100 };
const merchantBalance = {
  object: "balance", scope: "merchant", currency: "SGD", merchant_id: "mer_1", merchant_name: "Volt & Co.",
  available: 10422, reserve: 1200,
  next_release: { amount: 1200, at: "2026-12-04T12:00:00Z", payment_id: "pay_1" }, rules,
};
const capture = {
  id: "jrn_1", kind: "capture", description: "Capture SP-AAAA-BBBB", merchant_id: "mer_1", merchant_name: "Volt & Co.",
  payment_id: "pay_1", payment_reference: "SP-AAAA-BBBB", refund_id: null, payout_id: null,
  occurred_at: "2026-11-27T12:00:00Z", posted_at: "2026-11-27T12:00:00Z", backfilled: false,
  lines: [
    { account: "network_clearing", memo: "gross", amount: 12000, currency: "SGD" },
    { account: "fee_revenue", memo: "fee", amount: -378, currency: "SGD" },
    { account: "merchant_reserve", memo: "reserve", amount: -1200, currency: "SGD" },
    { account: "merchant_available", memo: "net", amount: -10422, currency: "SGD" },
  ],
};
const entries = { object: "list", count: 1, page: 1, page_size: 25, kinds: ["capture"], data: [capture] };
const noPayouts = { object: "list", count: 0, page: 1, page_size: 25, data: [] };
const noFiles = { object: "list", count: 0, page: 1, page_size: 25, data: [] };
const noStatements = { object: "list", count: 0, data: [] };
const settlementFile = {
  id: "stl_1", object: "settlement_file", livemode: false, merchant_id: "mer_1", merchant_name: "Volt & Co.",
  date: "2026-12-12", time_zone: "Asia/Singapore", currency: "SGD", rows: 3, sha256: "a".repeat(64),
  filename: "securepay-settlement-mer_1-2026-12-12-test.csv", created_at: "2026-12-12T16:15:00Z",
  csv_url: "/internal/settlements/stl_1/csv",
  summary: { opening_available: 0, opening_reserve: 0, gross: 12000, fees: -378, reserve: -1200, payouts: 0,
    net: 10422, closing_available: 10422, closing_reserve: 1200, counts: { capture: 1 }, balanced: true },
};

beforeEach(() => { document.cookie = "csrftoken=tok123"; });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); window.localStorage.clear(); });

function at(path: string) {
  window.history.pushState({}, "", `${import.meta.env.BASE_URL.replace(/\/$/, "")}${path}`);
  render(<App />);
}

describe("Balance", () => {
  it("describes the fee and reserve rules", () => {
    expect(rulesText(rules)).toBe("Fee 2.9% + S$ 0.30 per capture. 10% of each capture is held in reserve for 7 days.");
  });

  it("switches the balance, entries and payouts to live mode, and remembers it (v2)", async () => {
    const calls = mockFetch({
      "GET /me": () => json(operator),
      "GET /balance": () => json(merchantBalance),
      "GET /ledger/entries": () => json(entries),
      "GET /payouts": () => json(noPayouts),
      "GET /settlements": () => json(noFiles),
      "GET /merchant": () => json(ownMerchant()),
      "GET /statements": () => json(noStatements),
    });
    at("/balance");
    expect(await screen.findByText(/^Test mode\. /)).toBeTruthy();
    await waitFor(() => expect(calls.some((c) => c.url.includes("/balance?mode=test"))).toBe(true));
    fireEvent.click(screen.getByRole("switch", { name: "Live mode" }));
    expect(await screen.findByText(/^Live mode\. /)).toBeTruthy();
    await waitFor(() => {
      for (const path of ["/balance?mode=live", "/ledger/entries?mode=live", "/payouts?mode=live"]) {
        expect(calls.some((c) => c.url.includes(path))).toBe(true);
      }
    });
    expect(window.localStorage.getItem("securepay.dashboard.mode")).toBe("live");
    await expectAccessible();
  });

  it("shows an operator's balances and the lines of an entry", async () => {
    mockFetch({
      "GET /me": () => json(operator),
      "GET /balance": () => json(merchantBalance),
      "GET /ledger/entries": () => json(entries),
      "GET /payouts": () => json(noPayouts),
      "GET /settlements": () => json(noFiles),
      "GET /merchant": () => json(ownMerchant()),
      "GET /statements": () => json(noStatements),
    });
    at("/balance");
    expect(await screen.findByRole("heading", { name: "Balance" })).toBeTruthy();
    expect(await screen.findByText("S$ 104.22")).toBeTruthy();
    expect(screen.getByText("S$ 12.00")).toBeTruthy();
    const table = await screen.findByRole("table", { name: "Ledger entries" });
    expect(within(table).getByText("+S$ 104.22")).toBeTruthy();
    expect(within(table).getByText("+S$ 12.00")).toBeTruthy();
    await expectAccessible();

    fireEvent.click(within(table).getByRole("button", { name: "Open Capture jrn_1" }));
    const dialog = await screen.findByRole("dialog");
    const lines = within(dialog).getByRole("table", { name: "Lines of jrn_1" });
    expect(within(lines).getByText("S$ 120.00")).toBeTruthy();
    expect(within(lines).getByText("S$ 3.78")).toBeTruthy();
    expect(within(lines).getByText("S$ 0.00, balanced")).toBeTruthy();
  });

  it("pays out after checking the amount", async () => {
    let available = 10422;
    const calls = mockFetch({
      "GET /me": () => json(operator),
      "GET /balance": () => json({ ...merchantBalance, available }),
      "GET /ledger/entries": () => json(entries),
      "GET /payouts": () => json(noPayouts),
      "GET /settlements": () => json(noFiles),
      "GET /merchant": () => json(ownMerchant()),
      "GET /statements": () => json(noStatements),
      "POST /payouts": (body) => {
        const amount = (body as { amount: number }).amount;
        available -= amount;
        return json({ id: "po_1", object: "payout", amount, currency: "SGD", status: "paid",
          account_last4: "4821", merchant_id: "mer_1", created_at: "2026-11-27T13:00:00Z" }, 201);
      },
    });
    at("/balance");
    const amount = await screen.findByLabelText("Amount (S$)");
    fireEvent.change(amount, { target: { value: "500" } });
    fireEvent.click(screen.getByRole("button", { name: "Pay out" }));
    expect(await screen.findByText("Only S$ 104.22 is available.")).toBeTruthy();
    expect(calls.some((c) => c.method === "POST")).toBe(false);

    fireEvent.change(amount, { target: { value: "50.00" } });
    fireEvent.click(screen.getByRole("button", { name: "Pay out" }));
    expect(await screen.findByText("Paid out S$ 50.00 to your Kopi Bank account ending 4821.")).toBeTruthy();
    expect(calls.filter((c) => c.method === "POST").map((c) => c.body)).toEqual([{ amount: 5000, mode: "test" }]);
    // The gateway pays once per key, so a double click or a retry can't pay twice.
    expect(calls.find((c) => c.method === "POST")!.headers["Idempotency-Key"]).toMatch(/^dash-payout-/);
    await waitFor(() => expect(screen.getByText("S$ 54.22")).toBeTruthy());
  });

  it("asks for a Kopi Bank account, checks it with the bank and shows where payouts go (v2)", async () => {
    let merchant = ownMerchant({ bank: "DBS / POSB", account_name: "Volt & Co. Pte. Ltd.", account_last4: "6789",
      verified: false, verified_at: null });
    const calls = mockFetch({
      "GET /me": () => json(operator),
      "GET /balance": () => json(merchantBalance),
      "GET /ledger/entries": () => json(entries),
      "GET /settlements": () => json(noFiles),
      "GET /statements": () => json(noStatements),
      "GET /payouts": () => json({ ...noPayouts, count: 1, data: [
        { id: "po_1", object: "payout", amount: 5000, currency: "SGD", status: "pending", bank_reference: null,
          arrived_at: null, account_last4: "6789", merchant_id: "mer_1", created_at: "2026-11-28T05:00:00Z" }] }),
      "GET /merchant": () => json(merchant),
      "POST /merchant/payout-account": (body) => {
        const number = (body as { account_number: string }).account_number;
        if (number !== "482-10482-1") {
          return json({ error: { type: "invalid_request_error", code: "account_not_found",
            message: "Kopi Bank has no account with this number.", param: "account_number" } }, 422);
        }
        merchant = ownMerchant();
        return json(merchant);
      },
    });
    at("/balance");
    expect(await screen.findByText(/Payouts now go only to a Kopi Bank account that Kopi Bank has confirmed/)).toBeTruthy();
    expect(screen.getByText("Not confirmed")).toBeTruthy();
    expect(within(screen.getByRole("table", { name: "Payouts" })).getByText("On its way to the bank")).toBeTruthy();
    const form = screen.getByRole("form", { name: "Payout account" });
    expect((within(form).getByLabelText(/Name on the account/) as HTMLInputElement).value).toBe("Volt & Co. Pte. Ltd.");
    fireEvent.change(within(form).getByLabelText(/Kopi Bank account number/), { target: { value: "000-00000-0" } });
    fireEvent.click(within(form).getByRole("button", { name: "Check and save" }));
    expect(await screen.findByText("Kopi Bank has no account with this number.")).toBeTruthy();
    await expectAccessible();

    fireEvent.change(within(form).getByLabelText(/Kopi Bank account number/), { target: { value: "482-10482-1" } });
    fireEvent.click(within(form).getByRole("button", { name: "Check and save" }));
    expect(await screen.findByText("Volt & Co. Pte. Ltd. · ending 4821")).toBeTruthy();
    expect(screen.getByText(/^Confirmed /)).toBeTruthy();
    expect(screen.queryByRole("form", { name: "Payout account" })).toBeNull();
    expect(calls.filter((c) => c.method === "POST").map((c) => c.body)).toEqual([
      { bank: "Kopi Bank", account_name: "Volt & Co. Pte. Ltd.", account_number: "000-00000-0" },
      { bank: "Kopi Bank", account_name: "Volt & Co. Pte. Ltd.", account_number: "482-10482-1" },
    ]);
  });

  it("puts the Kopi Bank account first and says why Pay out waits until it is confirmed (v2)", async () => {
    mockFetch({
      "GET /me": () => json(operator),
      "GET /balance": () => json(merchantBalance),
      "GET /ledger/entries": () => json(entries),
      "GET /payouts": () => json(noPayouts),
      "GET /settlements": () => json(noFiles),
      "GET /merchant": () => json(ownMerchant(null)),
      "GET /statements": () => json(noStatements),
    });
    at("/balance");
    const reason = await screen.findByText("Add and confirm your Kopi Bank account first: payouts can only go there.");
    const payOut = screen.getByRole("button", { name: "Pay out" }) as HTMLButtonElement;
    expect(payOut.disabled).toBe(true);
    expect(payOut.getAttribute("aria-describedby")).toBe(reason.id);
    const account = screen.getByRole("heading", { name: "Payouts go to" });
    const tiles = screen.getByText("Available to pay out");
    expect(account.compareDocumentPosition(tiles) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    await expectAccessible();
  });

  it("keeps the simple view to balances, payouts and statements, with the accounting behind a button (v2)", async () => {
    const seller = { ...operator, developer_tools: false,
      merchant: { ...operator.merchant, seller_type: "personal", live_status: "approved" } };
    mockFetch({
      "GET /me": () => json(seller),
      "GET /balance": () => json({ ...merchantBalance,
        auto_payout: { hour_sgt: 9, next_run_at: "2026-12-24T01:00:00Z", wait_days: 7 } }),
      "GET /ledger/entries": () => json(entries),
      "GET /payouts": () => json({ ...noPayouts, count: 1, data: [
        { id: "po_9", object: "payout", amount: 5000, currency: "SGD", status: "paid", bank_reference: "KB-1",
          arrived_at: "2026-12-20T01:05:00Z", account_last4: "4821", merchant_id: "mer_1",
          created_at: "2026-12-20T01:00:00Z", automatic: true }] }),
      "GET /settlements": () => json(noFiles),
      "GET /merchant": () => json({ ...ownMerchant(), seller_type: "personal",
        limits: { monthly_cap: 200000, used_this_month: 125000, left_this_month: 75000, payout_wait_days: 7 } }),
      "GET /statements": () => json(noStatements),
    });
    at("/balance");
    expect(await screen.findByRole("heading", { level: 1, name: "Balance and payouts" })).toBeTruthy();
    expect(await screen.findByText(/per payment\. 10% of each payment is held/)).toBeTruthy();
    expect(screen.getByText(/goes to your Kopi Bank account by itself every day after 9 am \(Singapore time\)/)).toBeTruthy();
    expect(await screen.findByText("Your limits as a personal seller")).toBeTruthy();
    expect(screen.getByText("S$ 1,250.00 of S$ 2,000.00")).toBeTruthy();
    expect(screen.getByText("S$ 750.00")).toBeTruthy();
    expect(screen.getByText("7 days")).toBeTruthy();
    expect(within(await screen.findByRole("table", { name: "Payouts" })).getByText("Automatic")).toBeTruthy();
    expect(screen.getByRole("table", { name: "Monthly statements" })).toBeTruthy();
    expect(screen.getByRole("link", { name: /How this works/ }).getAttribute("href"))
      .toBe("https://www.securepaysg.me/help/getting-paid");
    expect(screen.queryByRole("table", { name: "Ledger entries" })).toBeNull();
    expect(screen.queryByRole("table", { name: "Settlement files" })).toBeNull();
    await expectAccessible();

    const toggle = screen.getByRole("button", { name: "Show accounting details" });
    expect(toggle.getAttribute("aria-expanded")).toBe("false");
    fireEvent.click(toggle);
    expect(toggle.getAttribute("aria-expanded")).toBe("true");
    const ledger = await screen.findByRole("table", { name: "Ledger entries" });
    expect(await within(ledger).findByRole("button", { name: "Open Payment received jrn_1" })).toBeTruthy();
    expect(screen.getByRole("table", { name: "Settlement files" })).toBeTruthy();
  });

  it("offers a PDF statement for each month in the selected mode", async () => {
    mockFetch({
      "GET /me": () => json(operator),
      "GET /balance": () => json(merchantBalance),
      "GET /ledger/entries": () => json(entries),
      "GET /payouts": () => json(noPayouts),
      "GET /settlements": () => json(noFiles),
      "GET /merchant": () => json(ownMerchant()),
      "GET /statements": () => json({ object: "list", count: 2, data: [
        { object: "statement", month: "2026-12", label: "December 2026", complete: false,
          filename: "securepay-statement-mer_1-2026-12.pdf", pdf_url: "/internal/statements/2026-12/pdf" },
        { object: "statement", month: "2026-11", label: "November 2026", complete: true,
          filename: "securepay-statement-mer_1-2026-11.pdf", pdf_url: "/internal/statements/2026-11/pdf" }] }),
    });
    at("/balance");
    const table = await screen.findByRole("table", { name: "Monthly statements" });
    expect(await within(table).findByText("To date")).toBeTruthy();
    expect(within(table).getByText("Complete")).toBeTruthy();
    const pdf = within(table).getByRole("link", { name: "Download the statement for November 2026" });
    expect(pdf.getAttribute("href")).toBe("/internal/statements/2026-11/pdf?mode=test");
    expect(pdf.getAttribute("download")).toBe("securepay-statement-mer_1-2026-11.pdf");
    await expectAccessible();
  });

  it("shows administrators the gateway books without a payout form", async () => {
    mockFetch({
      "GET /me": () => json(admin),
      "GET /balance": () => json({
        object: "balance", scope: "gateway", currency: "SGD", network_clearing: 12000, fee_revenue: 378,
        merchants_available: 10422, merchants_reserve: 1200, entries: 1, check: { ok: true, problems: [] },
        merchants: [{ merchant_id: "mer_1", merchant_name: "Volt & Co.", available: 10422, reserve: 1200 }], rules,
      }),
      "GET /ledger/entries": () => json(entries),
      "GET /settlements": () => json({ ...noFiles, count: 1, data: [settlementFile] }),
    });
    at("/balance");
    expect(await screen.findByText(/The books balance/)).toBeTruthy();
    const merchants = screen.getByRole("table", { name: "Merchant balances" });
    expect(within(merchants).getByText("Volt & Co.")).toBeTruthy();
    // v2 settlement files: every merchant's day, with a CSV download in the selected mode.
    const files = await screen.findByRole("table", { name: "Settlement files" });
    expect(within(files).getByText("2026-12-12")).toBeTruthy();
    const csv = within(files).getByRole("link", { name: "Download the CSV for 2026-12-12, Volt & Co." });
    expect(csv.getAttribute("href")).toBe("/internal/settlements/stl_1/csv?mode=test");
    expect(screen.queryByLabelText("Amount (S$)")).toBeNull();
    await expectAccessible();
  });

  it("is not offered to fraud analysts", async () => {
    mockFetch({
      "GET /me": () => json(analyst),
      "GET /payments": () => json({ count: 0, page: 1, page_size: 25, data: [],
        summary: { awaiting_capture: 0, unresolved: 0, blocked_today: 0 } }),
    });
    at("/balance");
    // UC-34 / UC-41: an "Access denied" message, not a silent move to another page.
    expect(await screen.findByText("Access denied")).toBeTruthy();
    expect(screen.queryByRole("link", { name: "Balance" })).toBeNull();
  });
});
