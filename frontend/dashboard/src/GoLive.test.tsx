// v2 small-merchant revision (docs/v2/SIGN-UP.md): going live, the personal seller tier, the
// getting-started checklist and the administrator's go-live review.
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import { expectAccessible } from "./a11y.testutil";

const json = (data: unknown, status = 200) =>
  new Response(JSON.stringify(data), { status, headers: { "Content-Type": "application/json" } });

function mockFetch(routes: Record<string, (body?: unknown) => Response>) {
  const calls: { url: string; method: string; body?: unknown }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const method = init?.method ?? "GET";
    const body = init?.body ? JSON.parse(String(init.body)) : undefined;
    calls.push({ url, method, body });
    const key = `${method} ${url.replace(/^\/internal/, "").split("?")[0]}`;
    const reply = routes[key];
    if (!reply) throw new Error(`unexpected ${key}`);
    return reply(body);
  }));
  return calls;
}

beforeEach(() => { document.cookie = "csrftoken=tok123"; });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); window.localStorage.clear(); });

function at(path: string) {
  window.history.pushState({}, "", `${import.meta.env.BASE_URL.replace(/\/$/, "")}${path}`);
  render(<App />);
}

const steps = (done: string[] = []) => ({
  steps: ["verify_email", "create_link", "test_payment", "share_link", "go_live"].map((key) => ({
    key, done: done.includes(key), ...(key === "create_link" ? { available: true } : {}),
  })),
  complete: done.length === 5, dismissed: false,
});

function own(over: Record<string, unknown> = {}) {
  return {
    id: "mer_7", name: "Tan Mei Ling", status: "active", registration_number: null, webhook_url: null,
    webhook_url_approved: false, api_key: null, live_api_key: null, can_generate_key: false, can_generate_live_key: false,
    seller_type: "personal", live_status: "not_started", live_status_reason: null, can_use_api: false, website: null,
    identity: null, payout_account: null, pending_request: null,
    limits: { monthly_cap: 200000, used_this_month: 125000, left_this_month: 75000, payout_wait_days: 7 },
    checklist: steps(["verify_email"]), ...over,
  };
}

const seller = (sellerType = "personal") => ({
  id: "stf_7", email: "meiling@example.com", name: "Tan Mei Ling", role: "merchant_operator", role_label: "Merchant operator",
  merchant: { id: "mer_7", name: "Tan Mei Ling", status: "active", seller_type: sellerType, live_status: "not_started" },
});

const verified = { verified: true, name: "TAN MEI LING", nric: "S****567D", verified_at: "2026-12-17T10:00:00Z" };

describe("Go live", () => {
  it("takes a personal seller through Singpass and then the payout account", async () => {
    let merchant = own();
    const calls = mockFetch({
      "GET /me": () => json(seller()),
      "GET /merchant": () => json(merchant),
      "GET /merchant/identity": () => json({ notice: "We ask Myinfo for your name and NRIC.", notice_version: "2026-12-17" }),
      "POST /merchant/identity": () => { merchant = own({ identity: verified }); return json(merchant); },
      "POST /merchant/go-live": () => {
        merchant = own({ identity: verified, live_status: "pending",
          payout_account: { bank: "Kopi Bank", account_name: "TAN MEI LING", account_last4: "6789", verified: true,
            verified_at: "2026-12-17T10:05:00Z" } });
        return json(merchant, 202);
      },
    });
    at("/go-live");
    expect(await screen.findByText("Personal seller · no UEN")).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Go live" })).toBeTruthy();
    expect(screen.getByText("S$ 1,250.00 of S$ 2,000.00")).toBeTruthy();
    expect(screen.getByText("7 days")).toBeTruthy();
    expect(await screen.findByText("We ask Myinfo for your name and NRIC.")).toBeTruthy();
    expect(screen.queryByLabelText(/NRIC or FIN/)).toBeNull();
    fireEvent.click(screen.getByRole("checkbox", { name: /I agree to share my name and NRIC/ }));
    fireEvent.change(screen.getByLabelText(/NRIC or FIN/), { target: { value: "s1234567d" } });
    fireEvent.change(screen.getByLabelText(/Full name as on NRIC/), { target: { value: "Tan Mei Ling" } });
    await expectAccessible();
    fireEvent.click(screen.getByRole("button", { name: "Continue with Singpass" }));

    expect(await screen.findByText("S****567D")).toBeTruthy();
    expect(calls.find((c) => c.url.endsWith("/merchant/identity") && c.method === "POST")!.body)
      .toEqual({ consent: true, nric: "S1234567D", name: "Tan Mei Ling" });
    // The account must be in the seller's own name, so the NRIC name is filled in.
    expect((screen.getByLabelText(/Name on the account/) as HTMLInputElement).value).toBe("TAN MEI LING");
    expect(screen.getByRole("heading", { name: "2. Where should we send your money?" })).toBeTruthy();
    expect(screen.getByText(/Payouts go to a Kopi Bank personal account/)).toBeTruthy();
    expect(screen.queryByRole("combobox", { name: /Bank/ })).toBeNull();
    fireEvent.change(screen.getByLabelText(/Kopi Bank account number/), { target: { value: "012-34567-89" } });
    fireEvent.click(screen.getByRole("checkbox", { name: "These details are correct" }));
    fireEvent.click(screen.getByRole("button", { name: "Send for checking" }));

    expect(await screen.findByText(/We are checking your details/)).toBeTruthy();
    expect(calls.find((c) => c.url.endsWith("/merchant/go-live"))!.body).toEqual({
      bank: "Kopi Bank", account_name: "TAN MEI LING", account_number: "012-34567-89", website: "", confirmed: true,
    });
    expect(screen.getByText("TAN MEI LING · ending 6789")).toBeTruthy();
    expect(screen.getByText(/^Confirmed /)).toBeTruthy();
    // While the request is checked, the account can't be changed.
    expect(screen.queryByRole("button", { name: "Change" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Send for checking" })).toBeNull();
  });

  it("asks a business for its UEN and shows why a request needs changes", async () => {
    const calls = mockFetch({
      "GET /me": () => json(seller("business")),
      "GET /merchant": () => json(own({ name: "Kopi Corner Pte. Ltd.", seller_type: "business", limits: null,
        live_status: "rejected", live_status_reason: "The UEN belongs to another business." })),
      "POST /merchant/go-live": () => json({ error: { type: "invalid_request_error", code: "invalid_field",
        message: "Enter a valid UEN.", param: "registration_number" } }, 400),
    });
    at("/go-live");
    expect(await screen.findByText(/The UEN belongs to another business\./)).toBeTruthy();
    expect(screen.queryByText(/Singpass/)).toBeNull();
    expect(screen.queryByText(/limits as a personal seller/)).toBeNull();
    expect(screen.getByText(/Payouts go to a Kopi Bank business account/)).toBeTruthy();
    fireEvent.change(screen.getByLabelText(/Kopi Bank account number/), { target: { value: "501-23456-78" } });
    fireEvent.change(screen.getByLabelText(/Registration number/), { target: { value: "bad" } });
    fireEvent.click(screen.getByRole("checkbox", { name: "These details are correct" }));
    fireEvent.click(screen.getByRole("button", { name: "Send for checking" }));
    expect(await screen.findByText("Enter a valid UEN.")).toBeTruthy();
    expect((calls.find((c) => c.method === "POST")!.body as Record<string, unknown>).registration_number).toBe("bad");
    await expectAccessible();
  });

  it("lets a live personal seller move up to a business", async () => {
    const calls = mockFetch({
      "GET /me": () => json(seller()),
      "GET /merchant": () => json(own({ identity: verified, live_status: "approved" })),
      "POST /merchant/upgrade": () => json(own({ identity: verified, live_status: "approved",
        pending_request: { id: "gol_1", kind: "upgrade", seller_type: "business", status: "pending",
          business_name: "Mei's Bakes", registration_number: "53412345A", website: null, bank: "Kopi Bank",
          account_name: "Mei's Bakes", account_last4: "4321", reason: null, created_at: "2026-12-17T10:00:00Z", decided_at: null } })),
    });
    at("/go-live");
    expect(await screen.findByText(/You can take real payments/)).toBeTruthy();
    // Live with no confirmed Kopi Bank account yet: the page asks for one.
    expect(screen.getByRole("form", { name: "Payout account" })).toBeTruthy();
    const upgrade = within(screen.getByRole("form", { name: "Move up to business" }));
    fireEvent.change(upgrade.getByLabelText(/Business name/), { target: { value: "Mei's Bakes" } });
    fireEvent.change(upgrade.getByLabelText(/Registration number/), { target: { value: "53412345A" } });
    fireEvent.change(upgrade.getByLabelText(/Name on the account/), { target: { value: "Mei's Bakes" } });
    fireEvent.change(upgrade.getByLabelText(/Kopi Bank account number/), { target: { value: "123-45043-21" } });
    fireEvent.click(upgrade.getByRole("button", { name: "Move up to business" }));
    expect(await screen.findByText(/We are checking your move up to Mei's Bakes/)).toBeTruthy();
    expect(calls.find((c) => c.method === "POST")!.url).toBe("/internal/merchant/upgrade");
    expect((calls.find((c) => c.method === "POST")!.body as Record<string, unknown>).bank).toBe("Kopi Bank");
  });

  it("hides API keys and webhooks from personal sellers and shows Go live", async () => {
    mockFetch({ "GET /me": () => json(seller()), "GET /merchant": () => json(own()),
      "GET /merchant/identity": () => json({ notice: "Notice.", notice_version: "v" }) });
    at("/go-live");
    fireEvent.click(await screen.findByRole("button", { name: "Open menu" }));
    const nav = await screen.findByRole("navigation", { name: "Main" });
    expect(within(nav).getByRole("link", { name: "Go live" })).toBeTruthy();
    expect(within(nav).queryByRole("link", { name: "API keys" })).toBeNull();
    expect(within(nav).queryByRole("link", { name: /Webhook/ })).toBeNull();
  });
});

describe("Getting started", () => {
  const overview = {
    today: { payments: 0, approved: 0, declined: 0, blocked: 0, verification_asked: 0, approved_volume: 0, approval_rate: null },
    daily: [], screening_7d: { allow: 0, verify: 0, block: 0, not_screened: 0 }, recent: [],
  };

  it("lists the steps, ticks off sharing and can be hidden", async () => {
    let merchant = own({ checklist: steps(["verify_email", "create_link", "test_payment"]) });
    const calls = mockFetch({
      "GET /me": () => json(seller()),
      "GET /overview": () => json(overview),
      "GET /merchant": () => json(merchant),
      "POST /merchant/checklist": (body) => {
        const action = (body as { action: string }).action;
        merchant = own({ checklist: action === "dismiss" ? { ...steps(["verify_email", "create_link", "test_payment", "share_link"]), dismissed: true }
          : steps(["verify_email", "create_link", "test_payment", "share_link"]) });
        return json(merchant);
      },
    });
    at("/overview");
    const card = (await screen.findByRole("heading", { name: "Get started" })).closest("div")!.parentElement!;
    expect(within(card).getByText("3 of 5 done")).toBeTruthy();
    expect(within(card).getByRole("link", { name: "Go live" })).toBeTruthy();
    expect(within(card).queryByRole("link", { name: "Make a link" })).toBeNull();
    await expectAccessible();
    fireEvent.click(screen.getByRole("button", { name: "I shared it" }));
    expect(await screen.findByText("4 of 5 done")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Hide" }));
    expect(await screen.findByRole("button", { name: "Show getting started" })).toBeTruthy();
    expect(calls.filter((c) => c.method === "POST").map((c) => c.body)).toEqual([{ action: "shared" }, { action: "dismiss" }]);
  });
});

describe("Go-live review", () => {
  const admin = { id: "stf_9", email: "admin@securepay.sg", name: "Admin", role: "administrator",
    role_label: "Administrator", merchant: null };
  const request = { id: "gol_2", kind: "go_live", seller_type: "personal", status: "pending", business_name: "Tan Mei Ling",
    registration_number: null, website: "https://instagram.com/meisbakes", bank: "DBS / POSB", account_name: "TAN MEI LING",
    account_last4: "6789", reason: null, created_at: "2026-12-17T10:00:00Z", decided_at: null };
  const merchant = {
    id: "mer_7", name: "Tan Mei Ling", status: "active", status_reason: null, webhook_url: null, webhook_url_approved: false,
    api_key: null, registration: null, created_at: "2026-12-16T10:00:00Z", seller_type: "personal", live_status: "pending",
    identity: { name: "TAN MEI LING", nric: "S****567D", verified_at: "2026-12-17T09:00:00Z" }, pending_request: request,
  };

  it("approves, and rejects only with a reason", async () => {
    const calls = mockFetch({
      "GET /me": () => json(admin),
      "GET /merchants": () => json({ data: [merchant] }),
      "POST /merchants/mer_7/live/approve": () => json({ ...merchant, pending_request: null, live_status: "approved" }),
      "POST /merchants/mer_7/live/reject": () => json({ ...merchant, pending_request: null, live_status: "rejected" }),
    });
    at("/merchants");
    const review = (await screen.findByRole("heading", { name: "Waiting to go live (1)" })).closest("div")!.parentElement!;
    expect(within(review).getByText("TAN MEI LING · S****567D")).toBeTruthy();
    expect(within(review).getByText("DBS / POSB · TAN MEI LING · ending 6789")).toBeTruthy();
    fireEvent.click(within(review).getByRole("button", { name: "Reject" }));
    const dialog = await screen.findByRole("dialog");
    const confirm = within(dialog).getByRole("button", { name: "Reject" }) as HTMLButtonElement;
    expect(confirm.disabled).toBe(true);
    fireEvent.change(within(dialog).getByLabelText(/Reason/), { target: { value: "The account name does not match." } });
    fireEvent.click(confirm);
    await waitFor(() => expect(calls.some((c) => c.url.endsWith("/live/reject"))).toBe(true));
    expect(calls.find((c) => c.url.endsWith("/live/reject"))!.body).toEqual({ reason: "The account name does not match." });
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    fireEvent.click(within(review).getByRole("button", { name: "Approve" }));
    await waitFor(() => expect(calls.some((c) => c.url.endsWith("/live/approve"))).toBe(true));
  });
});
