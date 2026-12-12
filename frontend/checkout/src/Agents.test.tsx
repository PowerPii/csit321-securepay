// v2 agentic payments (docs/v2/AGENTIC.md): give an AI agent a spending mandate on the
// account pages, see what it did, and revoke it.
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import Account from "./Account";
import { toCents } from "./account/Agents";
import { assertion, stubPasskeyDevice } from "./testPasskeys";

const ME = { id: "cus_x", full_name: "Jane Tan", email: "jane@example.com", idle_minutes: 15, idle_warning_minutes: 13 };
const CARD = {
  id: "card_" + "C".repeat(24), object: "saved_card", brand: "visa", last4: "4242", expiry_month: 12, expiry_year: 2030,
  network_token: { last4: "0007", expiry_month: 12, expiry_year: 2030 }, device: "Jane's phone",
  created_at: "2026-12-12T05:00:00Z", last_used_at: null,
};
const KEY = "A".repeat(43);
const MANDATE = {
  id: "mdt_" + "M".repeat(24), status: "active", agent: { name: "Shopping assistant", key_hint: "AAAAAAAA" },
  shop: { id: "mer_x", name: "Demo Shop" }, card: { id: CARD.id, brand: "visa", last4: "4242" }, currency: "SGD",
  per_payment_limit: 5000, total_limit: 5000, spent: 4590, remaining: 410, valid_until: "2026-12-20T05:00:00Z",
  created_at: "2026-12-13T05:00:00Z", approved_at: "2026-12-13T05:00:00Z", revoked_at: null,
  attempts: [
    { amount: 8000, currency: "SGD", outcome: "refused", reason: "mandate_amount_over_limit",
      message: "The amount is over the mandate's limit per payment.", payment: null, created_at: "2026-12-13T05:02:00Z" },
    { amount: 4590, currency: "SGD", outcome: "paid", reason: null, message: null,
      payment: { reference: "SP-ABC", status: "authorised" }, created_at: "2026-12-13T05:01:00Z" },
  ],
};
const LIST = (data: unknown[]) => ({ data, shops: [{ id: "mer_x", name: "Demo Shop" }], cards: [CARD],
  limits: { total: 100000, days: 30, count: 5 } });

type Reply = () => Response;
function mockFetch(replies: Record<string, Reply | Reply[]>) {
  const calls: { url: string; body: unknown }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    calls.push({ url, body: init?.body ? JSON.parse(String(init.body)) : null });
    const key = Object.keys(replies).sort((a, b) => b.length - a.length).find((k) => url.endsWith(k));
    if (!key) throw new Error(`unexpected ${url}`);
    const r = replies[key];
    return Array.isArray(r) ? r.shift()!() : r();
  }));
  return calls;
}
const json = (data: unknown, status = 200) =>
  new Response(JSON.stringify(data), { status, headers: { "Content-Type": "application/json" } });

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("AI agents on the account page", () => {
  it("gives an agent a mandate with the card's passkey", async () => {
    const device = stubPasskeyDevice({ get: assertion });
    const calls = mockFetch({
      "/me": () => json(ME),
      "/agents": [() => json(LIST([])), () => json(LIST([{ ...MANDATE, spent: 0, remaining: 5000, attempts: [] }]))],
      "/agents/options": () => json({ mandate: { ...MANDATE, status: "pending" },
        options: { challenge: "AAEC", rpId: "gateway.localhost", allowCredentials: [] } }),
      "/agents/approve": () => json(MANDATE),
    });
    render(<Account path="/account/agents" hash="" />);
    expect(await screen.findByText("You have not given any agent a mandate.")).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Agent name"), { target: { value: "Shopping assistant" } });
    fireEvent.change(screen.getByLabelText("Agent public key"), { target: { value: KEY } });
    fireEvent.change(screen.getByLabelText("Most per payment (S$)"), { target: { value: "50" } });
    fireEvent.change(screen.getByLabelText("Total (S$)"), { target: { value: "50.00" } });
    fireEvent.click(screen.getByRole("button", { name: "Approve with my passkey" }));
    expect(await screen.findByText(/may now pay Demo Shop/)).toBeTruthy();
    expect(device.get).toHaveBeenCalledTimes(1);
    const sent = calls.find((c) => c.url.endsWith("/agents/options"))!.body;
    expect(sent).toEqual({ agent_name: "Shopping assistant", agent_key: KEY, merchant: "mer_x",
      saved_card: CARD.id, per_payment_limit: 5000, total_limit: 5000, days: 7 });
    expect((calls.find((c) => c.url.endsWith("/agents/approve"))!.body as Record<string, unknown>).credential).toBeTruthy();
  });

  it("shows what the agent paid and what was refused, and revokes", async () => {
    stubPasskeyDevice({ get: assertion });
    const calls = mockFetch({
      "/me": () => json(ME),
      "/agents": [() => json(LIST([MANDATE])), () => json(LIST([{ ...MANDATE, status: "revoked" }]))],
      [`/agents/${MANDATE.id}/revoke`]: () => json({ ...MANDATE, status: "revoked" }),
    });
    render(<Account path="/account/agents" hash="" />);
    expect(await screen.findByText(/refused: The amount is over the mandate's limit per payment/)).toBeTruthy();
    expect(screen.getByText(/paid \(SP-ABC, authorised\)/)).toBeTruthy();
    expect(screen.getByText(/S\$ 45.90 of S\$ 50.00 used/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Revoke the mandate for Shopping assistant" }));
    expect(await screen.findByText(/can no longer pay with this mandate/)).toBeTruthy();
    expect(calls.some((c) => c.url.endsWith("/revoke"))).toBe(true);
  });

  it("checks the terms before asking for the passkey", async () => {
    const device = stubPasskeyDevice({ get: assertion });
    mockFetch({ "/me": () => json(ME), "/agents": () => json(LIST([])) });
    render(<Account path="/account/agents" hash="" />);
    fireEvent.click(await screen.findByRole("button", { name: "Approve with my passkey" }));
    expect(await screen.findByText("Give the agent a name.")).toBeTruthy();
    expect(screen.getByText("Paste the agent's public key: 43 characters.")).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Most per payment (S$)"), { target: { value: "80" } });
    fireEvent.click(screen.getByRole("button", { name: "Approve with my passkey" }));
    expect(await screen.findByText("Keep this at or under the total.")).toBeTruthy();
    expect(device.get).not.toHaveBeenCalled();
    expect(toCents("S$ 12.5")).toBe(1250);
    expect(Number.isNaN(toCents("12.345"))).toBe(true);
  });
});
