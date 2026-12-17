// v2 payment links (docs/v2/PAYMENT-LINKS.md): the page a shop's link or QR code opens.
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import axe from "axe-core";
import { afterEach, describe, expect, it, vi } from "vitest";
import LinkPage, { paymentIdFromSearch } from "./LinkPage";
import type { PaymentLinkPage } from "./api";
import { linkTokenFromPath } from "./format";

const TOKEN = "Ab3dEf6hIj9K";
const PAY = "pay_" + "C".repeat(24);
const SID = "cs_" + "D".repeat(24);

const link = (over: Partial<PaymentLinkPage> = {}): PaymentLinkPage => ({
  object: "payment_link", merchant: { name: "Auntie Mei's Bakes" }, livemode: false, name: "Pandan chiffon cake",
  description: "Whole cake, 20 cm", amount: 2500, currency: "SGD", active: true, ...over,
});

const json = (data: unknown, status = 200) =>
  new Response(JSON.stringify(data), { status, headers: { "Content-Type": "application/json" } });

function mockFetch(replies: Record<string, () => Response>) {
  const calls: { url: string; method: string }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    calls.push({ url, method: init?.method ?? "GET" });
    const key = Object.keys(replies).find((k) => url.endsWith(k));
    if (!key) throw new Error(`unexpected ${url}`);
    return replies[key]();
  }));
  return calls;
}

async function violations(): Promise<string[]> {
  const result = await axe.run(document.body, {
    runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"] },
    rules: { "color-contrast": { enabled: false } },
  });
  return result.violations.flatMap((v) => v.nodes.map((n) => `${v.id}: ${n.target.join(" ")}`));
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("payment link page", () => {
  it("reads the link token and the returning payment from the address", () => {
    expect(linkTokenFromPath(`/pay/l/${TOKEN}`)).toBe(TOKEN);
    expect(linkTokenFromPath(`/pay/l/${TOKEN}/`)).toBe(TOKEN);
    expect(linkTokenFromPath("/pay/l/short")).toBeNull();
    expect(linkTokenFromPath(`/pay/${SID}`)).toBeNull();
    expect(paymentIdFromSearch(`?payment_id=${PAY}`)).toBe(PAY);
    expect(paymentIdFromSearch("?payment_id=nope")).toBeNull();
  });

  it("shows the shop, the item and the price, and opens the checkout on Continue", async () => {
    const assign = vi.fn();
    vi.stubGlobal("location", { ...window.location, assign });
    const calls = mockFetch({
      [`/checkout/links/${TOKEN}`]: () => json(link()),
      [`/checkout/links/${TOKEN}/start`]: () => json({ session_id: SID, checkout_url: `https://x/pay/${SID}` }, 201),
    });
    render(<LinkPage token={TOKEN} search="" />);
    expect(await screen.findByRole("heading", { name: "Pandan chiffon cake" })).toBeTruthy();
    expect(screen.getByText("S$ 25.00")).toBeTruthy();
    expect(screen.getByText("Auntie Mei's Bakes")).toBeTruthy();
    expect(await violations()).toEqual([]);
    // Opening the page made no payment: only the GET so far.
    expect(calls.map((c) => c.method)).toEqual(["GET"]);
    fireEvent.click(screen.getByRole("button", { name: "Continue to payment" }));
    await waitFor(() => expect(assign).toHaveBeenCalledWith(`/pay/${SID}`));
    expect(calls[1]).toEqual({ url: `/checkout/links/${TOKEN}/start`, method: "POST" });
  });

  it("says when the shop turned the link off", async () => {
    mockFetch({ [`/checkout/links/${TOKEN}`]: () => json(link({ active: false })) });
    render(<LinkPage token={TOKEN} search="" />);
    expect(await screen.findByText(/isn't taking payments on this link/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Continue to payment" })).toBeNull();
  });

  it("thanks the shopper when the checkout sends them back paid", async () => {
    const calls = mockFetch({
      [`/checkout/links/${TOKEN}?payment_id=${PAY}`]: () => json(link({ payment: { reference: "SP-7KQ4-M2XD", paid: true } })),
    });
    render(<LinkPage token={TOKEN} search={`?payment_id=${PAY}`} />);
    expect(await screen.findByRole("heading", { name: "Thank you for your payment" })).toBeTruthy();
    expect(screen.getByText("SP-7KQ4-M2XD")).toBeTruthy();
    expect(screen.getByText("S$ 25.00 paid to Auntie Mei's Bakes")).toBeTruthy();
    expect(calls[0].url).toBe(`/checkout/links/${TOKEN}?payment_id=${PAY}`);
    expect(await violations()).toEqual([]);
  });

  it("offers another try when the payment did not go through", async () => {
    mockFetch({
      [`/checkout/links/${TOKEN}?payment_id=${PAY}`]: () => json(link({ payment: { reference: "SP-7KQ4-M2XD", paid: false } })),
    });
    render(<LinkPage token={TOKEN} search={`?payment_id=${PAY}`} />);
    expect(await screen.findByRole("heading", { name: "Your payment didn't go through" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Try again" })).toBeTruthy();
  });

  it("says a wrong link isn't valid", async () => {
    mockFetch({ [`/checkout/links/${TOKEN}`]: () => json({ error: { code: "resource_not_found", message: "No such resource." } }, 404) });
    render(<LinkPage token={TOKEN} search="" />);
    expect(await screen.findByRole("heading", { name: "This payment link isn't valid" })).toBeTruthy();
  });
});
