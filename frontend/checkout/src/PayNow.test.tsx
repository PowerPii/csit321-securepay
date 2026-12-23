// v2 simulated PayNow at the checkout (docs/v2/PAYNOW.md): pick PayNow, see the QR, the page
// asks every few seconds and carries on once the shopper has paid at Kopi Bank.
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import type { Session } from "./api";
import { PAYNOW_POLL_MS } from "./checkout/PayNowPay";

const SID = "cs_" + "A".repeat(24);
const QR = {
  status: "waiting" as const, qr_svg: "data:image/svg+xml;base64,PHN2Zy8+",
  bank_url: "https://bank.localhost/paynow#pnr_AAAAAAAAAAAAAAAAAAAAAAAA", bank: "Kopi Bank",
  reference: "SP-ABC123", expires_at: new Date(Date.now() + 1800_000).toISOString(),
};

function session(over: Partial<Session> = {}): Session {
  return {
    session_id: SID, status: "created", result: "open", merchant: { name: "Demo Shop" },
    amount: 8990, currency: "SGD", order_reference: "ORD-1042", description: "Wireless mouse × 1", line_items: null,
    reference: null, email_required: false, customer_email_masked: "a•••@example.com", card: null,
    expires_at: new Date(Date.now() + 3600_000).toISOString(), submitted_at: null, authorised_at: null,
    return_url: "https://shop.localhost/orders/1042/return?payment_id=pay_x", verification: null,
    payment_method: "card", paynow: null, ...over,
  };
}

const waiting = (over: Partial<Session> = {}) => session({ payment_method: "paynow", paynow: QR, ...over });
const paid = session({
  result: "approved", status: "authorised", reference: "SP-ABC123", authorised_at: new Date().toISOString(),
  payment_method: "paynow", paynow: { ...QR, status: "paid", qr_svg: null, bank_url: null },
});

const json = (data: unknown, status = 200) =>
  new Response(JSON.stringify(data), { status, headers: { "Content-Type": "application/json" } });

function mockFetch(replies: Record<string, () => Response>) {
  const calls: { url: string; body: unknown }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    if (url === "/customer/me") return json({ error: { code: "sign_in_required", message: "x" } }, 401);
    const key = Object.keys(replies).find((k) => url.endsWith(k));
    calls.push({ url, body: init?.body ? JSON.parse(String(init.body)) : null });
    if (!key) throw new Error(`unexpected ${url}`);
    return replies[key]();
  }));
  return calls;
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

describe("PayNow at the checkout", () => {
  it("asks for consent, then shows the QR with the shown amount sent", async () => {
    const calls = mockFetch({ [SID]: () => json(session()), "/paynow": () => json(waiting()) });
    render(<App path={`/pay/${SID}`} />);
    fireEvent.click(await screen.findByRole("button", { name: "PayNow" }));
    fireEvent.click(screen.getByRole("button", { name: "Show PayNow QR" }));
    expect(await screen.findByText("Agree to the privacy notice to pay.")).toBeTruthy();
    fireEvent.click(screen.getByLabelText(/SecurePay uses my details/));
    fireEvent.click(screen.getByRole("button", { name: "Show PayNow QR" }));
    expect(await screen.findByRole("img", { name: /PayNow QR code for S\$ 89.90 to Demo Shop/ })).toBeTruthy();
    expect(screen.getByRole("link", { name: "Open Kopi Bank" }).getAttribute("href")).toBe(QR.bank_url);
    expect(screen.queryByText(/simulated|sandbox|no real money/i)).toBeNull();
    const start = calls.find((c) => c.url.endsWith("/paynow"));
    expect(start?.body).toEqual({ amount: 8990, currency: "SGD", privacy_consent: true });
  });

  it("does not offer PayNow for other currencies", async () => {
    mockFetch({ [SID]: () => json(session({ currency: "USD" })) });
    render(<App path={`/pay/${SID}`} />);
    await screen.findByLabelText("Card number");
    expect(screen.queryByRole("button", { name: "PayNow" })).toBeNull();
  });

  it("asks every few seconds and shows the result once the shopper has paid", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let checks = 0;
    mockFetch({
      [SID]: () => json(waiting()),
      "/paynow/check": () => { checks += 1; return json(checks < 2 ? waiting() : paid); },
    });
    render(<App path={`/pay/${SID}`} />);
    await screen.findByText("Scan to pay with PayNow");
    await act(() => vi.advanceTimersByTimeAsync(PAYNOW_POLL_MS));
    expect(screen.getByText("Scan to pay with PayNow")).toBeTruthy();
    await act(() => vi.advanceTimersByTimeAsync(PAYNOW_POLL_MS));
    expect(await screen.findByText("Payment successful")).toBeTruthy();
    expect(screen.getByText("PayNow")).toBeTruthy();
    expect(checks).toBe(2);
  });

  it("keeps the QR when the bank is slow to answer", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    mockFetch({
      [SID]: () => json(waiting()),
      "/paynow/check": () => json({ error: { code: "bank_unavailable", message: "x" } }, 503),
    });
    render(<App path={`/pay/${SID}`} />);
    await screen.findByText("Scan to pay with PayNow");
    await act(() => vi.advanceTimersByTimeAsync(PAYNOW_POLL_MS));
    expect(screen.getByText("Scan to pay with PayNow")).toBeTruthy();
  });

  it("goes back to the card form on \"Pay by card instead\"", async () => {
    mockFetch({ [SID]: () => json(waiting()), "/paynow/cancel": () => json(session()) });
    render(<App path={`/pay/${SID}`} />);
    fireEvent.click(await screen.findByRole("button", { name: "Pay by card instead" }));
    expect(await screen.findByLabelText("Card number")).toBeTruthy();
    expect(screen.queryByText(/That PayNow code ended/)).toBeNull();
  });

  it("checks at once when the shopper comes back to the page, one request at a time", async () => {
    let checks = 0;
    mockFetch({ [SID]: () => json(waiting()), "/paynow/check": () => { checks += 1; return json(paid); } });
    render(<App path={`/pay/${SID}`} />);
    await screen.findByText("Scan to pay with PayNow");
    fireEvent.focus(window);
    fireEvent.focus(window); // still waiting for the first reply: no second request
    expect(await screen.findByText("Payment successful")).toBeTruthy();
    expect(checks).toBe(1);
  });

  it("waits for each reply before asking again", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let checks = 0;
    let answer: (r: Response) => void = () => undefined;
    mockFetch({
      [SID]: () => json(waiting()),
      "/paynow/check": () => { checks += 1; return new Promise<Response>((r) => { answer = r; }) as unknown as Response; },
    });
    render(<App path={`/pay/${SID}`} />);
    await screen.findByText("Scan to pay with PayNow");
    await act(() => vi.advanceTimersByTimeAsync(PAYNOW_POLL_MS * 4));
    expect(checks).toBe(1); // the bank has not answered yet
    await act(async () => { answer(json(waiting())); });
    await act(() => vi.advanceTimersByTimeAsync(PAYNOW_POLL_MS + 1000));
    expect(checks).toBe(2);
  });

  it("says once that the code ended when the QR closes without a payment", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    mockFetch({ [SID]: () => json(waiting()), "/paynow/check": () => json(session()) });
    render(<App path={`/pay/${SID}`} />);
    await screen.findByText("Scan to pay with PayNow");
    await act(() => vi.advanceTimersByTimeAsync(PAYNOW_POLL_MS));
    const notice = await screen.findByText("That PayNow code ended, so nothing was paid. Pay by card, or get a new code.");
    expect(notice.getAttribute("role")).toBe("status");
    expect(screen.getByLabelText("Card number")).toBeTruthy();
  });

  it("does not say the shopper paid when the checkout ended with the code still open", async () => {
    mockFetch({ [SID]: () => json({ ...paid, result: "expired", status: "expired" }) });
    render(<App path={`/pay/${SID}`} />);
    expect(await screen.findByText(/If you paid this by PayNow, Kopi Bank gives the money back/)).toBeTruthy();
    expect(screen.queryByText(/Kopi Bank gives the money you paid/)).toBeNull();
  });

  it("says the bank gives the money back when a paid PayNow payment does not go ahead", async () => {
    mockFetch({ [SID]: () => json({ ...paid, result: "not_completed", status: "blocked" }) });
    render(<App path={`/pay/${SID}`} />);
    expect(await screen.findByText(/Kopi Bank gives the money you paid by PayNow back/)).toBeTruthy();
  });
});
