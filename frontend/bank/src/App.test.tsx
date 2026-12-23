import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import axe from "axe-core";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import type { Account } from "./api";
import { signed, sgd } from "./format";

const account: Account = {
  account_id: "acct_x",
  name: "Ana Tan",
  email: "ana@example.com",
  account_number: "123-45678-9",
  balance: 100_000,
  pending: 4_590,
  available: 95_410,
  card: { brand: "visa", type: "debit", last4: "4242", expiry_month: 12, expiry_year: 2030 },
  transactions: [
    {
      reference: "SPB000000001",
      kind: "card_payment",
      status: "pending",
      amount: -4_590,
      balance_after: null,
      description: "Demo Shop",
      created_at: "2026-12-02T08:00:00Z",
      posted_at: null,
    },
    {
      reference: "SPB000000000",
      kind: "deposit",
      status: "posted",
      amount: 100_000,
      balance_after: 100_000,
      description: "Welcome credit",
      created_at: "2026-12-02T07:00:00Z",
      posted_at: "2026-12-02T07:00:00Z",
    },
  ],
  messages: [
    {
      three_ds_id: "3ds_x",
      from: "Kopi Bank",
      sent_at: "2026-12-02T08:00:00Z",
      code: "482913",
      status: "pending",
      text: "Kopi Bank: 482913 is your code to approve S$600.00 at Demo Shop with your card ending 4242.",
    },
  ],
};

function reply(status: number, body?: object) {
  return Promise.resolve(new Response(body ? JSON.stringify(body) : null, { status }));
}

let fetchMock: ReturnType<typeof vi.fn>;

beforeEach(() => {
  window.history.replaceState(null, "", "/");
  fetchMock = vi.fn();
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("format", () => {
  it("shows Singapore dollars with a sign for statement lines", () => {
    expect(sgd(123456)).toBe("S$1,234.56");
    expect(signed(-4590)).toBe("−S$45.90");
    expect(signed(100)).toBe("+S$1.00");
  });
});

describe("Kopi Bank", () => {
  it("offers sign-in when signed out and opens an account", async () => {
    fetchMock.mockImplementationOnce(() => reply(401, { error: { code: "not_signed_in", message: "Please sign in." } }));
    render(<App />);
    expect(await screen.findByRole("heading", { name: "Sign in to online banking" })).toBeTruthy();
    fireEvent.click(screen.getByRole("tab", { name: "Open an account" }));
    fireEvent.change(screen.getByLabelText("Your name"), { target: { value: "Ana Tan" } });
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "ana@example.com" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "correct horse battery" } });
    fetchMock.mockImplementationOnce(() => reply(201, account));
    fireEvent.click(screen.getByRole("button", { name: "Open my account" }));
    expect(await screen.findByText("Hello, Ana")).toBeTruthy();
    const [url, init] = fetchMock.mock.calls[1];
    expect(url).toBe("/api/signup");
    expect(JSON.parse(init.body)).toEqual({
      kind: "personal",
      name: "Ana Tan",
      email: "ana@example.com",
      password: "correct horse battery",
    });
  });

  it("shows a field error from the bank", async () => {
    fetchMock.mockImplementationOnce(() => reply(401, {}));
    render(<App />);
    fireEvent.click(await screen.findByRole("tab", { name: "Open an account" }));
    fetchMock.mockImplementationOnce(() =>
      reply(400, { error: { code: "weak_password", message: "This password is too short.", param: "password" } }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Open my account" }));
    expect(await screen.findByText("This password is too short.")).toBeTruthy();
    expect(screen.getByLabelText("Password").getAttribute("aria-invalid")).toBe("true");
  });

  it("shows balances, the waiting code, the latest activity and reveals the card with the password", async () => {
    fetchMock.mockImplementationOnce(() => reply(200, account));
    const { container } = render(<App />);
    expect(await screen.findByText("S$954.10")).toBeTruthy(); // available
    expect(screen.getByText("On hold")).toBeTruthy();
    expect(screen.getByText("−S$45.90")).toBeTruthy();
    expect(screen.getByText("•••• •••• •••• 4242")).toBeTruthy();
    expect(screen.getByRole("heading", { name: "A checkout is waiting for you" })).toBeTruthy();
    expect(screen.getByLabelText("Code 4 8 2 9 1 3")).toBeTruthy();
    // The Add money panel reads like a real bank's: no test or pretend wording.
    const topUp = screen.getByRole("group", { name: "Add money" });
    expect(topUp.textContent).toContain("Balances stop at S$10,000.");
    expect(topUp.textContent).not.toMatch(/pretend|test|sandbox|trying payments|not real/i);
    fireEvent.click(screen.getByRole("button", { name: "Show card details" }));
    fireEvent.change(screen.getByLabelText(/Enter your password/), { target: { value: "correct horse battery" } });
    fetchMock.mockImplementationOnce(() =>
      reply(200, { ...account.card, number: "4571301234567890", cvc: "123" }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Show" }));
    expect(await screen.findAllByText("4571 3012 3456 7890")).toHaveLength(2); // face and details
    expect(screen.getByText("CVC 123")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Copy card number" })).toBeTruthy();
    const results = await axe.run(container, { rules: { "color-contrast": { enabled: false } } });
    expect(results.violations.map((v) => v.id)).toEqual([]);
  });

  it("moves between sections, shows texts in Messages and filters Activity", async () => {
    fetchMock
      .mockImplementationOnce(() => reply(200, account))
      .mockImplementationOnce(() => reply(200, { object: "list", count: 0, data: [] }));
    const { container } = render(<App />);
    await screen.findByText("Hello, Ana");
    const nav = screen.getByRole("navigation", { name: "Online banking" });
    expect(nav.textContent).toContain("1 waiting"); // the code waiting in Messages
    fireEvent.click(screen.getByRole("link", { name: /Messages/ }));
    expect(screen.getByRole("heading", { name: "Messages" })).toBeTruthy();
    expect(screen.getByText("Waiting for this code", { exact: false })).toBeTruthy();
    expect(window.location.hash).toBe("#messages");
    fireEvent.click(screen.getByRole("link", { name: /Activity/ }));
    fireEvent.click(screen.getByRole("button", { name: "Money in" }));
    expect(screen.queryByText("Demo Shop")).toBeNull();
    expect(screen.getByText("Welcome credit")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "All" }));
    fireEvent.click(screen.getByRole("button", { name: /Demo Shop/ }));
    expect(screen.getByText("Held on your account")).toBeTruthy();
    expect(screen.getByText("SPB000000001")).toBeTruthy();
    const results = await axe.run(container, { rules: { "color-contrast": { enabled: false } } });
    expect(results.violations.map((v) => v.id)).toEqual([]);
  });

  it("opens a business account under its UEN", async () => {
    fetchMock.mockImplementationOnce(() => reply(401, {}));
    render(<App />);
    fireEvent.click(await screen.findByRole("tab", { name: "Open an account" }));
    fireEvent.click(screen.getByRole("radio", { name: /Business/ }));
    expect(screen.getByRole("heading", { name: "Open a business account" })).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Registered business name"), { target: { value: "Kopi Corner Pte. Ltd." } });
    fireEvent.change(screen.getByLabelText("UEN"), { target: { value: "53123456A" } });
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "hello@kopi.example" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "correct horse battery" } });
    fetchMock.mockImplementationOnce(() =>
      reply(201, { ...account, kind: "business", name: "Kopi Corner Pte. Ltd.", registration_number: "53123456A" }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Open my account" }));
    expect(await screen.findByText("Business account", { exact: false })).toBeTruthy();
    expect(JSON.parse(fetchMock.mock.calls[1][1].body)).toEqual({
      kind: "business",
      name: "Kopi Corner Pte. Ltd.",
      email: "hello@kopi.example",
      password: "correct horse battery",
      registration_number: "53123456A",
    });
  });

  it("approves a card payment in Messages", async () => {
    const waiting = {
      ...account,
      messages: [{ ...account.messages[0], can_approve: true, amount: 60_000, merchant_name: "Demo Shop", last4: "4242" }],
    };
    fetchMock.mockImplementationOnce(() => reply(200, waiting));
    render(<App />);
    await screen.findByText("Hello, Ana");
    fireEvent.click(screen.getByRole("link", { name: /Messages/ }));
    const approved = {
      ...account,
      messages: [{ ...waiting.messages[0], status: "authenticated", can_approve: false }],
    };
    fetchMock.mockImplementationOnce(() => reply(200, approved));
    fireEvent.click(screen.getByRole("button", { name: "Approve payment" }));
    expect(await screen.findByText("Payment approved", { exact: false })).toBeTruthy();
    const [url, init] = fetchMock.mock.calls[1];
    expect(url).toBe("/api/approvals/3ds_x");
    expect(JSON.parse(init.body)).toEqual({ decision: "approve" });
    expect(screen.queryByRole("button", { name: "Approve payment" })).toBeNull();
  });

  it("lists monthly statements under Activity, each a PDF download", async () => {
    window.history.replaceState(null, "", "/#activity");
    fetchMock.mockImplementation((url: string) =>
      url === "/api/statements"
        ? reply(200, {
            object: "list",
            count: 2,
            data: [
              { object: "statement", month: "2026-12", label: "December 2026", complete: false,
                filename: "kopi-bank-statement-7890-2026-12.pdf", pdf_url: "/api/statements/2026-12.pdf" },
              { object: "statement", month: "2026-11", label: "November 2026", complete: true,
                filename: "kopi-bank-statement-7890-2026-11.pdf", pdf_url: "/api/statements/2026-11.pdf" },
            ],
          })
        : reply(200, account),
    );
    const { container } = render(<App />);
    expect(await screen.findByRole("heading", { name: "Monthly statements" })).toBeTruthy();
    const pdf = await screen.findByRole("link", { name: "Download the statement for November 2026 (PDF)" });
    expect(pdf.getAttribute("href")).toBe("/api/statements/2026-11.pdf");
    expect(pdf.getAttribute("download")).toBe("kopi-bank-statement-7890-2026-11.pdf");
    expect(screen.getByText("To date")).toBeTruthy();
    const results = await axe.run(container, { rules: { "color-contrast": { enabled: false } } });
    expect(results.violations.map((v) => v.id)).toEqual([]);
  });

  it("goes back to sign-in when the session has ended", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    fetchMock.mockImplementationOnce(() => reply(200, account));
    render(<App />);
    await screen.findByText("Hello, Ana");
    fetchMock.mockImplementationOnce(() => reply(401, { error: { code: "not_signed_in", message: "Please sign in." } }));
    await act(async () => {
      vi.advanceTimersByTime(10_000);
    });
    await waitFor(() => expect(screen.getByRole("heading", { name: "Sign in to online banking" })).toBeTruthy());
    vi.useRealTimers();
  });
});

describe("disputes (v2 chargebacks)", () => {
  const posted = {
    reference: "SPB000000002",
    kind: "card_payment" as const,
    status: "posted" as const,
    amount: -4_590,
    balance_after: 95_410,
    description: "Demo Shop",
    created_at: "2026-12-02T08:00:00Z",
    posted_at: "2026-12-02T08:05:00Z",
    approved_with_code: true,
    disputable: true,
  };

  it("disputes a posted payment, and fraud is not offered after the bank's own code", async () => {
    fetchMock.mockImplementationOnce(() => reply(200, { ...account, transactions: [posted], messages: [] }));
    const { container } = render(<App />);
    await screen.findByText("Hello, Ana");
    fireEvent.click(screen.getByRole("button", { name: /Demo Shop/ })); // open the receipt
    fireEvent.click(screen.getByRole("button", { name: /Dispute the payment to Demo Shop/ }));
    const fraud = screen.getByLabelText(/I didn't make this payment/) as HTMLInputElement;
    expect(fraud.disabled).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "Dispute payment" }));
    expect(await screen.findByText("Choose what went wrong.")).toBeTruthy();
    fireEvent.click(screen.getByLabelText("I paid but never got it"));
    const dispute = {
      case_id: "7K2Q9X1MZ4",
      reference: posted.reference,
      shop: "Demo Shop",
      reason: "product_not_received",
      details: "",
      amount: 4_590,
      status: "open",
      shop_answer: null,
      created_at: "2026-12-02T09:00:00Z",
      closed_at: null,
    };
    fetchMock.mockImplementationOnce(() =>
      reply(201, { ...account, transactions: [{ ...posted, disputable: false }], messages: [], disputes: [dispute] }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Dispute payment" }));
    await waitFor(() => expect(screen.queryByRole("button", { name: "Dispute payment" })).toBeNull());
    fireEvent.click(screen.getByRole("link", { name: /Disputes/ }));
    expect(await screen.findByText(/We gave you the money back/)).toBeTruthy();
    const [path, init] = fetchMock.mock.calls[1];
    expect(path).toBe("/api/disputes");
    expect(JSON.parse(init.body)).toEqual({ reference: posted.reference, reason: "product_not_received", details: "" });
    const results = await axe.run(container, { rules: { "color-contrast": { enabled: false } } });
    expect(results.violations.map((v) => v.id)).toEqual([]);
  });

  it("shows the shop's answer and sends the holder's decision", async () => {
    const answered = {
      case_id: "7K2Q9X1MZ4",
      reference: posted.reference,
      shop: "Demo Shop",
      reason: "product_not_received",
      details: "",
      amount: 4_590,
      status: "shop_answered",
      shop_answer: "Delivered on 3 Dec, signed for by A. Tan.",
      created_at: "2026-12-02T09:00:00Z",
      closed_at: null,
    };
    fetchMock.mockImplementationOnce(() => reply(200, { ...account, messages: [], disputes: [answered] }));
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "Read the answer" }));
    expect(await screen.findByText("Delivered on 3 Dec, signed for by A. Tan.")).toBeTruthy();
    fetchMock.mockImplementationOnce(() =>
      reply(200, { ...account, messages: [], disputes: [{ ...answered, status: "resolved_for_you" }] }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Keep my dispute" }));
    expect(await screen.findByText("Closed: you keep the money.")).toBeTruthy();
    const [path, init] = fetchMock.mock.calls[1];
    expect(path).toBe("/api/disputes/7K2Q9X1MZ4/decide");
    expect(JSON.parse(init.body)).toEqual({ decision: "keep_dispute" });
  });
});
