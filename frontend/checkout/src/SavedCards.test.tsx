// v2 network tokens (docs/v2/NETWORK-TOKENS.md): save a card with a passkey on the account
// pages, and pay with it at checkout.
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import Account from "./Account";
import App from "./App";
import type { Session } from "./api";
import { assertion, stubPasskeyDevice } from "./testPasskeys";

const SID = "cs_" + "A".repeat(24);
const ME = { id: "cus_x", full_name: "Jane Tan", email: "jane@example.com", idle_minutes: 15, idle_warning_minutes: 13 };
const CARD = {
  id: "card_" + "C".repeat(24), object: "saved_card", brand: "visa", last4: "4242", expiry_month: 12, expiry_year: 2030,
  network_token: { last4: "0007", expiry_month: 12, expiry_year: 2030 }, device: "Jane's phone",
  created_at: "2026-12-12T05:00:00Z", last_used_at: null,
};

function session(over: Partial<Session> = {}): Session {
  return {
    session_id: SID, status: "created", result: "open", merchant: { name: "Demo Shop" },
    amount: 8990, currency: "SGD", order_reference: "ORD-1042", description: null, line_items: null,
    reference: null, email_required: false, customer_email_masked: "j•••@example.com", card: null,
    expires_at: new Date(Date.now() + 3600_000).toISOString(), submitted_at: null, authorised_at: null,
    return_url: "https://shop.localhost/orders/1042/return?payment_id=pay_x", verification: null, ...over,
  };
}

type Reply = () => Response;
function mockFetch(replies: Record<string, Reply | Reply[]>) {
  const calls: { url: string; body: unknown }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    calls.push({ url, body: init?.body ? JSON.parse(String(init.body)) : null });
    const key = Object.keys(replies).find((k) => url.endsWith(k));
    if (!key) throw new Error(`unexpected ${url}`);
    const r = replies[key];
    return Array.isArray(r) ? r.shift()!() : r();
  }));
  return calls;
}

const json = (data: unknown, status = 200) =>
  new Response(JSON.stringify(data), { status, headers: { "Content-Type": "application/json" } });
const OPTIONS = () => json({ options: { challenge: "AAEC", rpId: "gateway.localhost", allowCredentials: [] } });

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("saved cards on the account page", () => {
  it("saves a card with the passkey and lists it with its token", async () => {
    const device = stubPasskeyDevice({ get: assertion });
    const calls = mockFetch({
      "/me": () => json(ME),
      "/cards": [() => json({ data: [], limit: 5, has_passkey: true }),
        () => json({ data: [CARD], limit: 5, has_passkey: true })],
      "/cards/options": OPTIONS,
      "/cards/save": () => json(CARD, 201),
    });
    render(<Account path="/account/cards" hash="" />);
    expect(await screen.findByText("You have no saved cards.")).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Card number"), { target: { value: "4242424242424242" } });
    fireEvent.change(screen.getByLabelText("Expiry"), { target: { value: "1230" } });
    fireEvent.change(screen.getByLabelText("CVV"), { target: { value: "123" } });
    fireEvent.click(screen.getByRole("button", { name: "Save with my passkey" }));
    expect(await screen.findByText(/It pays only with "Jane's phone"/)).toBeTruthy();
    expect(await screen.findByText(/token •••• 0007/)).toBeTruthy();
    expect(device.get).toHaveBeenCalledTimes(1);
    const sent = calls.find((c) => c.url.endsWith("/cards/save"))!.body as Record<string, unknown>;
    expect(sent).toMatchObject({ number: "4242424242424242", expiry_month: 12, expiry_year: 2030, cvc: "123" });
    expect(sent.credential).toBeTruthy();
  });

  it("asks for a passkey first", async () => {
    stubPasskeyDevice({ get: assertion });
    mockFetch({ "/me": () => json(ME), "/cards": () => json({ data: [], limit: 5, has_passkey: false }) });
    render(<Account path="/account/cards" hash="" />);
    expect(await screen.findByRole("button", { name: "Add a passkey" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Save with my passkey" })).toBeNull();
  });
});

describe("paying with a saved card at checkout", () => {
  it("pays with the card's passkey and never sends a card number", async () => {
    const device = stubPasskeyDevice({ get: assertion });
    const calls = mockFetch({
      [SID]: () => json(session()),
      "/customer/me": () => json(ME),
      "/saved-cards": () => json({ data: [CARD], signed_in: true }),
      "/saved-card/options": OPTIONS,
      "/saved-card/pay": () => json(session({
        status: "authorised", result: "approved", reference: "SP-AAAA-BBBB",
        authorised_at: "2026-12-12T05:00:00Z", card: { brand: "visa", last4: "4242", network_token_last4: "0007" },
      })),
    });
    render(<App path={`/pay/${SID}`} />);
    expect(await screen.findByText("Pay with a saved card")).toBeTruthy();
    fireEvent.click(screen.getByRole("checkbox"));
    fireEvent.click(screen.getByRole("button", { name: /Pay S\$ 89.90 with passkey/ }));
    await waitFor(() => expect(device.get).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(calls.some((c) => c.url.endsWith("/saved-card/pay"))).toBe(true));
    const sent = calls.find((c) => c.url.endsWith("/saved-card/pay"))!.body as Record<string, unknown>;
    expect(sent).toMatchObject({ saved_card: CARD.id, privacy_consent: true, amount: 8990, currency: "SGD" });
    expect(JSON.stringify(sent)).not.toContain("number");
  });

  it("offers the card form instead", async () => {
    stubPasskeyDevice({ get: assertion });
    mockFetch({
      [SID]: () => json(session()),
      "/customer/me": () => json(ME),
      "/saved-cards": () => json({ data: [CARD], signed_in: true }),
    });
    render(<App path={`/pay/${SID}`} />);
    fireEvent.click(await screen.findByRole("button", { name: "Pay with another card" }));
    expect(screen.getByLabelText("Card number")).toBeTruthy();
  });
});
