// Disputes page (v2 chargebacks, docs/v2/CHARGEBACKS.md).
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import { expectAccessible } from "./a11y.testutil";

const json = (data: unknown, status = 200) =>
  new Response(JSON.stringify(data), { status, headers: { "Content-Type": "application/json" } });

function mockFetch(routes: Record<string, () => Response>) {
  const calls: { key: string; url: string; body: unknown }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const key = `${init?.method ?? "GET"} ${url.replace(/^\/internal/, "").split("?")[0]}`;
    calls.push({ key, url, body: init?.body ? JSON.parse(String(init.body)) : null });
    const reply = routes[key];
    if (!reply) throw new Error(`unexpected ${key}`);
    return reply();
  }));
  return calls;
}

const person = (role: string, label: string) => ({ id: "stf_3", email: "x@securepay.test", name: "Sam Tan", role,
  role_label: label, merchant: role === "merchant_operator" ? { id: "mer_1", name: "Demo Shop" } : null });
const dispute = {
  id: "dp_7Hq2Lw9XcV4bN8mK3pR6tY1z", object: "dispute", livemode: false, payment_id: "pay_1", payment_reference: "SP-3DMT-LETM",
  amount: 4590, currency: "SGD", fee: 1500, reason: "product_not_received", status: "needs_response", evidence: null,
  respond_by: "2026-12-09T09:00:00Z", created_at: "2026-12-02T09:00:00Z", updated_at: "2026-12-02T09:00:00Z",
  closed_at: null, merchant_id: "mer_1", merchant_name: "Demo Shop",
};
const list = (data: unknown[], needs = 1) => ({ count: data.length, page: 1, page_size: 25, needs_response: needs, data });
const EVIDENCE = "Delivered on 3 Dec, signed for by A. Tan (tracking SG123456).";

beforeEach(() => { document.cookie = "csrftoken=tok123"; });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

function at(path: string) {
  window.history.pushState({}, "", `${import.meta.env.BASE_URL.replace(/\/$/, "")}${path}`);
  render(<App />);
}

describe("disputes", () => {
  it("lets an operator challenge a dispute with evidence", async () => {
    const calls = mockFetch({
      "GET /me": () => json(person("merchant_operator", "Merchant operator")),
      "GET /alerts/unread": () => json({ unread: 0, latest_at: null }),
      "GET /disputes": () => json(list([dispute])),
      [`GET /disputes/${dispute.id}`]: () => json(dispute),
      [`POST /disputes/${dispute.id}/challenge`]: () => json({ ...dispute, status: "under_review", evidence: EVIDENCE }),
    });
    at("/disputes");
    expect(await screen.findByText("1 dispute needs your answer.")).toBeTruthy();
    expect(calls.find((c) => c.key === "GET /disputes")!.url).toContain("status=open");
    fireEvent.click(screen.getByRole("button", { name: "Open dispute of SP-3DMT-LETM" }));
    expect(await screen.findByText("S$ 45.90 plus a S$ 15.00 dispute fee")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Challenge" }));
    const send = screen.getByRole("button", { name: "Send evidence" }) as HTMLButtonElement;
    expect(send.disabled).toBe(true); // nothing typed yet
    fireEvent.change(screen.getByLabelText("Your evidence"), { target: { value: EVIDENCE } });
    fireEvent.click(send);
    await waitFor(() => expect(calls.some((c) => c.key === `POST /disputes/${dispute.id}/challenge`)).toBe(true));
    expect(calls.find((c) => c.key === `POST /disputes/${dispute.id}/challenge`)!.body).toEqual({ evidence: EVIDENCE });
  });

  it("lets an operator accept a dispute", async () => {
    const calls = mockFetch({
      "GET /me": () => json(person("merchant_operator", "Merchant operator")),
      "GET /alerts/unread": () => json({ unread: 0, latest_at: null }),
      "GET /disputes": () => json(list([dispute])),
      [`GET /disputes/${dispute.id}`]: () => json(dispute),
      [`POST /disputes/${dispute.id}/accept`]: () => json({ ...dispute, status: "lost" }),
    });
    at("/disputes");
    fireEvent.click(await screen.findByRole("button", { name: "Open dispute of SP-3DMT-LETM" }));
    const accept = await screen.findByRole("button", { name: "Accept" });
    // One click only asks: accepting can't be undone.
    fireEvent.click(accept);
    expect(screen.getByRole("dialog", { name: "Accept this dispute?" })).toBeTruthy();
    expect(screen.getByText("Accept and let the shopper keep S$ 45.90? You can't challenge it later.")).toBeTruthy();
    expect(calls.some((c) => c.key.startsWith("POST"))).toBe(false);
    const back = screen.getByRole("button", { name: "Back" });
    expect(document.activeElement).toBe(back);
    await expectAccessible();
    fireEvent.click(back);
    await waitFor(() => expect(document.activeElement).toBe(screen.getByRole("button", { name: "Accept" })));
    expect(calls.some((c) => c.key.startsWith("POST"))).toBe(false);

    fireEvent.click(screen.getByRole("button", { name: "Accept" }));
    fireEvent.click(screen.getByRole("button", { name: "Accept dispute" }));
    await waitFor(() => expect(calls.some((c) => c.key === `POST /disputes/${dispute.id}/accept`)).toBe(true));
  });

  it("counts disputes that need an answer in the menu", async () => {
    const calls = mockFetch({
      "GET /me": () => json(person("merchant_operator", "Merchant operator")),
      "GET /alerts/unread": () => json({ unread: 0, latest_at: null }),
      "GET /disputes": () => json(list([dispute], 2)),
    });
    at("/disputes");
    fireEvent.click(await screen.findByRole("button", { name: "Open menu" }));
    const nav = await screen.findByRole("navigation", { name: "Main" });
    expect(await within(nav).findByRole("link", { name: /Disputes.*2 need your answer/ })).toBeTruthy();
    expect(calls.some((c) => c.key === "GET /disputes" && c.url.includes("status=needs_response")
      && c.url.includes("mode=test"))).toBe(true);
  });

  it("lets an administrator look but not answer", async () => {
    mockFetch({
      "GET /me": () => json(person("administrator", "Administrator")),
      "GET /alerts/unread": () => json({ unread: 0, latest_at: null }),
      "GET /disputes": () => json(list([dispute])),
      [`GET /disputes/${dispute.id}`]: () => json(dispute),
    });
    at("/disputes");
    expect(await screen.findByText("Demo Shop")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Open dispute of SP-3DMT-LETM" }));
    expect(await screen.findByText("Not received")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Challenge" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Accept" })).toBeNull();
  });
});
