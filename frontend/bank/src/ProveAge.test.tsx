// v2 ZK age proofs: the bank's "Prove your age" page (docs/v2/ZK-AGE.md).
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import { b64urlEncode, parseRequest, returnAllowed } from "./ProveAge";

const fullProve = vi.fn();
vi.mock("snarkjs", () => ({ groth16: { fullProve: (...a: unknown[]) => fullProve(...a) } }));

const request = {
  v: 1, shop: "Demo Shop", minimum_age: 18, cutoff: 20081212, challenge: "123456789",
  return: "https://gateway.example.test/pay/cs_BBBBBBBBBBBBBBBBBBBBBBBB",
};
const base = {
  account_id: "acct_x", name: "Ana Tan", email: "ana@example.com", account_number: "1",
  balance: 0, pending: 0, available: 0, transactions: [], messages: [],
  card: { brand: "visa", type: "debit", last4: "4242", expiry_month: 12, expiry_year: 2030 },
};
const reply = (status: number, body?: object) =>
  Promise.resolve(new Response(body ? JSON.stringify(body) : null, { status }));
const assign = vi.fn();

beforeEach(() => {
  vi.stubGlobal("fetch", vi.fn());
  Object.defineProperty(window, "location", {
    configurable: true,
    value: { pathname: "/prove-age", hash: "#" + b64urlEncode(JSON.stringify(request)),
      host: "bank.example.test", assign },
  });
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); assign.mockReset(); fullProve.mockReset(); });

function route(handlers: Record<string, () => Promise<Response>>) {
  vi.mocked(fetch).mockImplementation(((url: string, init?: RequestInit) => {
    const key = `${init?.method ?? "GET"} ${url}`;
    const h = handlers[key];
    if (!h) throw new Error(`unexpected ${key}`);
    return h();
  }) as typeof fetch);
}

describe("prove your age", () => {
  it("only sends proofs back to a SecurePay checkout page", () => {
    expect(returnAllowed("https://gateway.example.test/pay/cs_AAAAAAAAAAAAAAAAAAAAAAAA", "bank.example.test")).toBe(true);
    expect(returnAllowed("https://evil.example/pay/cs_AAAAAAAAAAAAAAAAAAAAAAAA", "bank.example.test")).toBe(false);
    expect(returnAllowed("http://gateway.example.test/pay/cs_AAAAAAAAAAAAAAAAAAAAAAAA", "bank.example.test")).toBe(false);
    expect(returnAllowed("https://gateway.example.test/other", "bank.example.test")).toBe(false);
    expect(parseRequest("#" + b64urlEncode(JSON.stringify({ ...request, return: "https://evil.example/pay/cs_CCCCCCCCCCCCCCCCCCCCCCCC" })))).toBeNull();
    expect(parseRequest("#garbage")).toBeNull();
  });

  it("makes the proof in the browser and returns only the proof", async () => {
    route({
      "GET /api/account": () => reply(200, { ...base, birth_date_on_file: true }),
      "POST /api/age-credential": () => reply(200, { birth: 19990315, salt: "42",
        credential: '{"object":"age_credential","commitment":"777"}', signature: "t=1,v1=ab" }),
    });
    fullProve.mockResolvedValue({ proof: { pi_a: ["1"] }, publicSignals: ["777", "20081212", "123456789"] });
    render(<App />);
    expect(await screen.findByText(/asks whether you are 18 or over/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Prove it" }));
    await waitFor(() => expect(assign).toHaveBeenCalled());
    expect(fullProve.mock.calls[0][0]).toEqual({ birth: 19990315, salt: "42", commitment: "777",
      cutoff: 20081212, challenge: "123456789" });
    const target = assign.mock.calls[0][0] as string;
    expect(target.startsWith("https://gateway.example.test/pay/cs_BBBBBBBBBBBBBBBBBBBBBBBB#age_proof=")).toBe(true);
    expect(target).not.toContain("19990315");
    // The bank API refuses a POST that is not JSON (415), even with nothing to send.
    const credentialCall = vi.mocked(fetch).mock.calls.find(([u]) => u === "/api/age-credential");
    const init = credentialCall?.[1] as RequestInit;
    expect(new Headers(init.headers).get("Content-Type")).toBe("application/json");
    expect(init.body).toBe("{}");
  });

  it("says so, and sends nothing, when the shopper is too young", async () => {
    route({
      "GET /api/account": () => reply(200, { ...base, birth_date_on_file: true }),
      "POST /api/age-credential": () => reply(200, { birth: 20100601, salt: "1", credential: "{}", signature: "s" }),
    });
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "Prove it" }));
    expect(await screen.findByText(/says you are under 18/)).toBeTruthy();
    expect(fullProve).not.toHaveBeenCalled();
  });

  it("asks for the date of birth first when the bank has none", async () => {
    route({
      "GET /api/account": () => reply(200, { ...base, birth_date_on_file: false }),
      "POST /api/birth-date": () => reply(200, { ...base, birth_date_on_file: true }),
    });
    render(<App />);
    fireEvent.change(await screen.findByLabelText("Date of birth"), { target: { value: "1999-03-15" } });
    fireEvent.click(screen.getByRole("button", { name: "Save date of birth" }));
    expect(await screen.findByRole("button", { name: "Prove it" })).toBeTruthy();
  });
});
