import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import axe from "axe-core";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Account } from "./api";
import Pay, { toCents } from "./Pay";
import Receive from "./Receive";

const account: Account = {
  account_id: "acct_x",
  kind: "personal",
  name: "Ana Tan",
  email: "ana@example.com",
  account_number: "123-45678-9",
  balance: 100_000,
  pending: 0,
  available: 100_000,
  card: { brand: "visa", type: "debit", last4: "4242", expiry_month: 12, expiry_year: 2030 },
  transactions: [],
  messages: [],
  paynow: null,
  transfer_limit: { daily: 500_000, left_today: 500_000 },
};

function reply(status: number, body?: object) {
  return Promise.resolve(new Response(body ? JSON.stringify(body) : null, { status }));
}

let fetchMock: ReturnType<typeof vi.fn>;

beforeEach(() => {
  fetchMock = vi.fn();
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("amounts", () => {
  it("reads dollars into cents", () => {
    expect(toCents("12.5")).toBe(1250);
    expect(toCents("S$1,234.56")).toBe(123456);
    expect(toCents("7")).toBe(700);
    expect(toCents("1.234")).toBeNull();
    expect(toCents("abc")).toBeNull();
  });
});

describe("Pay", () => {
  it("sends money to an account number after showing whose it is", async () => {
    const done = vi.fn();
    const { container } = render(<Pay account={account} onDone={done} onError={vi.fn()} />);
    fireEvent.click(screen.getByRole("tab", { name: "To an account number" }));
    fireEvent.change(screen.getByLabelText("Kopi Bank account number"), { target: { value: "300-05312-3" } });
    fetchMock.mockImplementationOnce(() =>
      reply(200, { object: "payee", account_number: "300-05312-3", name: "Kopi Corner Pte. Ltd.", kind: "business" }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Continue" }));
    expect(await screen.findByText("Kopi Corner Pte. Ltd.")).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Amount (S$)"), { target: { value: "12.50" } });
    fireEvent.change(screen.getByLabelText("Note (optional)"), { target: { value: "Lunch" } });
    fetchMock.mockImplementationOnce(() => reply(201, { transaction: "SPB1", account }));
    fireEvent.click(screen.getByRole("button", { name: "Send to Kopi Corner Pte. Ltd." }));
    expect(await screen.findByText(/Sent S\$12.50 to Kopi Corner/)).toBeTruthy();
    expect(JSON.parse(fetchMock.mock.calls[1][1].body)).toEqual({
      account_number: "300-05312-3",
      amount: 1250,
      note: "Lunch",
    });
    expect(done).toHaveBeenCalledWith(account);
    const results = await axe.run(container, { rules: { "color-contrast": { enabled: false } } });
    expect(results.violations.map((v) => v.id)).toEqual([]);
  });

  it("pays a PayNow mobile number from Scan and Pay", async () => {
    render(<Pay account={account} onDone={vi.fn()} onError={vi.fn()} />);
    fireEvent.change(screen.getByLabelText("Or pay a mobile number or UEN"), { target: { value: "9876 5432" } });
    fetchMock.mockImplementationOnce(() =>
      reply(200, {
        object: "scan",
        type: "payee",
        payload: "000201...",
        name: "B** T**",
        proxy_type: "mobile",
        amount: null,
        amount_editable: true,
        reference: null,
      }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Continue" }));
    expect(await screen.findByText("B** T**")).toBeTruthy();
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({ proxy: "9876 5432" });
    fireEvent.click(screen.getByRole("button", { name: "Pay" }));
    expect(await screen.findByText("Enter an amount, for example 12.50.")).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Amount (S$)"), { target: { value: "5" } });
    fetchMock.mockImplementationOnce(() => reply(201, { transaction: "SPB2", account }));
    fireEvent.click(screen.getByRole("button", { name: "Pay" }));
    expect(await screen.findByText("Sent S$5.00 to B** T** by PayNow.")).toBeTruthy();
    expect(JSON.parse(fetchMock.mock.calls[1][1].body)).toEqual({ payload: "000201...", amount: 500 });
  });

  it("pays a shop's checkout code at its set amount", async () => {
    render(<Pay account={account} onDone={vi.fn()} onError={vi.fn()} />);
    fireEvent.change(screen.getByLabelText("Or pay a mobile number or UEN"), { target: { value: "T26SP0001K" } });
    const paynow = {
      object: "paynow_request",
      request_id: "pnr_x",
      shop: "Volt & Co",
      reference: "SP-AB12-CD34",
      amount: 4_590,
      currency: "SGD",
      status: "open",
      expires_at: "2026-12-02T08:15:00Z",
      paid_at: null,
      paid_by_you: false,
    };
    fetchMock.mockImplementationOnce(() =>
      reply(200, { object: "scan", type: "checkout", request_id: "pnr_x", paynow }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Continue" }));
    expect(await screen.findByText("Volt & Co")).toBeTruthy();
    fetchMock.mockImplementationOnce(() => reply(200, { paynow: { ...paynow, status: "paid" }, account }));
    fireEvent.click(screen.getByRole("button", { name: "Pay S$45.90" }));
    expect(await screen.findByText(/Paid S\$45.90 to Volt & Co/)).toBeTruthy();
    expect(fetchMock.mock.calls[1][0]).toBe("/api/paynow/pnr_x/pay");
  });
});

describe("Receive", () => {
  it("links a mobile number to PayNow and shows the QR code", async () => {
    const done = vi.fn();
    const { rerender } = render(<Receive account={account} onDone={done} onError={vi.fn()} />);
    fireEvent.change(screen.getByLabelText("Mobile number"), { target: { value: "9123 4567" } });
    const linked = {
      ...account,
      paynow: { proxy_type: "mobile", proxy: "+65 9123 4567", qr_payload: "000201", qr_svg: "data:image/svg+xml,x" },
    } as Account;
    fetchMock.mockImplementationOnce(() => reply(200, linked));
    fireEvent.click(screen.getByRole("button", { name: "Link to PayNow" }));
    await vi.waitFor(() => expect(done).toHaveBeenCalledWith(linked));
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({ mobile: "9123 4567" });
    rerender(<Receive account={linked} onDone={done} onError={vi.fn()} />);
    expect(screen.getByRole("img", { name: "PayNow QR code for Ana Tan" })).toBeTruthy();
    expect(screen.getByText("+65 9123 4567")).toBeTruthy();
  });

  it("shows a business account's UEN code and where payouts come from", () => {
    const business = {
      ...account,
      kind: "business",
      registration_number: "53123456A",
      paynow: { proxy_type: "uen", proxy: "53123456A", qr_payload: "000201", qr_svg: "data:image/svg+xml,x" },
    } as Account;
    render(<Receive account={business} onDone={vi.fn()} onError={vi.fn()} />);
    expect(screen.getByText(/add this account number in your SecurePay dashboard/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Unlink this mobile number" })).toBeNull();
  });
});
