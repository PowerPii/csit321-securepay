// Payment links page (v2 small-merchant revision, docs/v2/PAYMENT-LINKS.md).
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import { expectAccessible } from "./a11y.testutil";
import { qrFileName } from "./routes/PaymentLinks";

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

const person = (role: string, label: string) => ({ id: "stf_3", email: "x@securepay.test", name: "Sam Tan", role,
  role_label: label, merchant: role === "merchant_operator" ? { id: "mer_1", name: "Demo Shop" } : null });
const QR = "data:image/svg+xml;charset=utf-8,%3Csvg%3E%3C%2Fsvg%3E";
const link = {
  id: "plink_7Hq2Lw9XcV4bN8mK3pR6tY1z", object: "payment_link", livemode: false,
  url: "https://localhost:8443/pay/l/Ab3dE5gH7jK9", name: "Pandan chiffon cake", description: "Whole cake, 20 cm",
  amount: 2500, currency: "SGD", active: true, created_at: "2026-12-17T03:10:00Z", paid_count: 0, paid_total: 0,
};
const empty = { count: 0, page: 1, page_size: 25, data: [] };
const operator = {
  "GET /me": () => json(person("merchant_operator", "Merchant operator")),
  "GET /alerts/unread": () => json({ unread: 0, latest_at: null }),
};

beforeEach(() => { document.cookie = "csrftoken=tok123"; });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

function at(path: string) {
  window.history.pushState({}, "", `${import.meta.env.BASE_URL.replace(/\/$/, "")}${path}`);
  render(<App />);
}

describe("payment links", () => {
  it("lets an operator make a link and shows its address and QR code", async () => {
    const calls = mockFetch({
      ...operator,
      "GET /payment-links": () => json(empty),
      "POST /payment-links": () => json({ ...link, qr_svg: QR }, 201),
      [`GET /payment-links/${link.id}`]: () => json({ ...link, qr_svg: QR }),
    });
    at("/payment-links");
    expect(await screen.findByText(/No links yet/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "New payment link" }));
    fireEvent.change(screen.getByLabelText(/Item/), { target: { value: "  Pandan chiffon cake " } });
    fireEvent.change(screen.getByLabelText(/Price/), { target: { value: "25" } });
    fireEvent.change(screen.getByLabelText(/Description/), { target: { value: "Whole cake, 20 cm" } });
    fireEvent.click(screen.getByRole("button", { name: "Make link" }));
    expect(await screen.findByText(/Your link is ready/)).toBeTruthy();
    expect(screen.getByTestId("link-url").textContent).toBe(link.url);
    expect(screen.getByRole("img", { name: "QR code for Pandan chiffon cake" }).getAttribute("src")).toBe(QR);
    expect(screen.getByRole("link", { name: "Download QR code" }).getAttribute("download"))
      .toBe("pandan-chiffon-cake-qr.svg");
    const sent = calls.find((c) => c.key === "POST /payment-links")!;
    expect(sent.body).toEqual({ name: "Pandan chiffon cake", amount: 2500, description: "Whole cake, 20 cm", mode: "test" });
    expect(sent.headers["Idempotency-Key"]).toMatch(/^dash-link-/);
    await expectAccessible();
  });

  it("says the link was copied, or how to copy it, and offers the phone's share sheet", async () => {
    const writeText = vi.fn().mockResolvedValueOnce(undefined).mockRejectedValueOnce(new Error("denied"));
    const share = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText } });
    Object.defineProperty(navigator, "share", { configurable: true, value: share });
    try {
      mockFetch({
        ...operator,
        "GET /payment-links": () => json({ ...empty, count: 1, data: [link] }),
        [`GET /payment-links/${link.id}`]: () => json({ ...link, qr_svg: QR }),
      });
      at("/payment-links");
      expect(await screen.findByText(/shoppers pay by card or PayNow/)).toBeTruthy();
      expect(screen.getByRole("link", { name: /How this works/ }).getAttribute("href"))
        .toBe("https://www.securepaysg.me/help/payment-links");
      fireEvent.click(await screen.findByRole("button", { name: "Open link Pandan chiffon cake" }));
      const dialog = await screen.findByRole("dialog");
      fireEvent.click(await within(dialog).findByRole("button", { name: "Copy link" }));
      expect(await within(dialog).findByText("Link copied")).toBeTruthy();
      expect(writeText).toHaveBeenCalledWith(link.url);
      expect(within(dialog).getByRole("status").textContent).toBe("Link copied");
      fireEvent.click(within(dialog).getByRole("button", { name: "Copy link" }));
      expect(await within(dialog).findByText("Couldn't copy: press and hold the link to copy it")).toBeTruthy();
      fireEvent.click(within(dialog).getByRole("button", { name: "Share" }));
      expect(share).toHaveBeenCalledWith(expect.objectContaining({ url: link.url, title: "Pandan chiffon cake" }));
      await expectAccessible();
    } finally {
      Reflect.deleteProperty(navigator, "clipboard");
      Reflect.deleteProperty(navigator, "share");
    }
  });

  it("offers no Share button where the browser has no share sheet", async () => {
    mockFetch({
      ...operator,
      "GET /payment-links": () => json({ ...empty, count: 1, data: [link] }),
      [`GET /payment-links/${link.id}`]: () => json({ ...link, qr_svg: QR }),
    });
    at("/payment-links");
    fireEvent.click(await screen.findByRole("button", { name: "Open link Pandan chiffon cake" }));
    const dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByRole("button", { name: "Copy link" })).toBeTruthy();
    expect(within(dialog).queryByRole("button", { name: "Share" })).toBeNull();
  });

  it("checks the price before sending anything", async () => {
    const calls = mockFetch({ ...operator, "GET /payment-links": () => json(empty) });
    at("/payment-links");
    fireEvent.click(await screen.findByRole("button", { name: "New payment link" }));
    fireEvent.change(screen.getByLabelText(/Item/), { target: { value: "Cake" } });
    fireEvent.change(screen.getByLabelText(/Price/), { target: { value: "0.10" } });
    fireEvent.click(screen.getByRole("button", { name: "Make link" }));
    expect(await screen.findByText("S$ 0.50 to S$ 10,000.00")).toBeTruthy();
    expect(calls.some((c) => c.key === "POST /payment-links")).toBe(false);
  });

  it("lists links with what they have taken and turns one off", async () => {
    const paid = { ...link, paid_count: 3, paid_total: 7500 };
    const calls = mockFetch({
      ...operator,
      "GET /payment-links": () => json({ ...empty, count: 1, data: [paid] }),
      [`GET /payment-links/${link.id}`]: () => json({ ...paid, qr_svg: QR }),
      [`POST /payment-links/${link.id}/active`]: () => json({ ...paid, active: false, qr_svg: QR }),
    });
    at("/payment-links");
    const row = (await screen.findByRole("button", { name: "Open link Pandan chiffon cake" })).closest("tr")!;
    expect(within(row as HTMLElement).getByText("3 · S$ 75.00")).toBeTruthy();
    fireEvent.click(within(row as HTMLElement).getByRole("button"));
    expect(await screen.findByText(/Paid 3 times, S\$ 75.00 in all/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Turn off link" }));
    expect(await screen.findByText(/This link is turned off/)).toBeTruthy();
    const sent = calls.find((c) => c.key === `POST /payment-links/${link.id}/active`)!;
    expect(sent.body).toEqual({ active: false });
  });

  it("is only for merchant operators", async () => {
    mockFetch({
      "GET /me": () => json(person("administrator", "Administrator")),
      "GET /alerts/unread": () => json({ unread: 0, latest_at: null }),
    });
    at("/payment-links");
    expect(await screen.findByText("Access denied")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "New payment link" })).toBeNull();
    expect(screen.queryByRole("link", { name: "Payment links" })).toBeNull();
  });

  it("names the QR download after the item", () => {
    expect(qrFileName("Kueh lapis (box of 6)!")).toBe("kueh-lapis-box-of-6-qr.svg");
    expect(qrFileName("蛋糕")).toBe("payment-link-qr.svg");
  });
});
