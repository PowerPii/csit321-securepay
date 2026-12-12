// v2 ZK age proofs (docs/v2/ZK-AGE.md): the checkout's age step.
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import type { Session } from "./api";
import { proofFromHash } from "./checkout/AgeCheck";

const SID = "cs_" + "A".repeat(24);
const PROVE = "https://bank.localhost/prove-age#abc";
const session = (over: Partial<Session> = {}): Session => ({
  session_id: SID, status: "created", result: "open", merchant: { name: "Demo Shop" },
  amount: 2490, currency: "SGD", order_reference: "ORD-1", description: null, line_items: null,
  reference: null, email_required: false, customer_email_masked: null, card: null,
  expires_at: new Date(Date.now() + 3600_000).toISOString(), submitted_at: null, authorised_at: null,
  return_url: "https://shop.localhost/return", verification: null,
  age_check: { minimum_age: 18, verified: false, prove_url: PROVE }, ...over,
});
const json = (data: unknown, status = 200) =>
  new Response(JSON.stringify(data), { status, headers: { "Content-Type": "application/json" } });
const b64url = (s: string) => btoa(s).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");

afterEach(() => { cleanup(); vi.unstubAllGlobals(); window.history.replaceState(null, "", "/"); });

describe("age check", () => {
  it("asks for the bank's proof before the card form", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json(session())));
    render(<App path={`/pay/${SID}`} />);
    const link = await screen.findByRole("link", { name: "Prove it with SecurePay Bank" });
    expect(link.getAttribute("href")).toBe(PROVE);
    expect(screen.getByRole("heading", { name: "Are you 18 or over?" })).toBeTruthy();
    expect(screen.queryByLabelText(/card number/i)).toBeNull();
  });

  it("sends the proof from the bank back to the gateway, then shows the card form", async () => {
    const proof = { proof: { pi_a: ["1"] }, public_signals: ["1", "2", "3"], credential: "{}", signature: "s" };
    window.history.replaceState(null, "", `/pay/${SID}#age_proof=${b64url(JSON.stringify(proof))}`);
    const sent: unknown[] = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
      if (url.endsWith("/age-proof")) {
        sent.push(JSON.parse(String(init?.body)));
        return json(session({ age_check: { minimum_age: 18, verified: true, prove_url: null } }));
      }
      if (url === "/customer/me") return json({ error: { code: "sign_in_required", message: "x" } }, 401);
      return json(session());
    }));
    render(<App path={`/pay/${SID}`} />);
    await waitFor(() => expect(sent).toEqual([proof]));
    await waitFor(() => expect(screen.queryByRole("heading", { name: "Are you 18 or over?" })).toBeNull());
    expect(window.location.hash).toBe("");
  });

  it("reads only a well-formed answer", () => {
    expect(proofFromHash("#age_proof=" + b64url('{"a":1}'))).toEqual({ a: 1 });
    expect(proofFromHash("#age_proof=%%%")).toBeNull();
    expect(proofFromHash("#other")).toBeNull();
  });
});
