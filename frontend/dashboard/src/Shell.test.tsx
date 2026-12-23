// The dashboard shell (v2 polish, Dec 2026): the test-mode bar, the mode label on phones, the
// Help link, page titles, the shared loading state and a session that ends during an action.
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import { expectAccessible } from "./a11y.testutil";

type Reply = () => Response | Promise<Response>;
const json = (data: unknown, status = 200) =>
  new Response(JSON.stringify(data), { status, headers: { "Content-Type": "application/json" } });
const unauthorised = () => json({ error: { code: "not_signed_in", message: "Sign in to the dashboard." } }, 401);

function mockFetch(routes: Record<string, Reply | Reply[]>) {
  const calls: { key: string; url: string }[] = [];
  const used: Record<string, number> = {};
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const key = `${init?.method ?? "GET"} ${url.replace(/^\/internal/, "").split("?")[0]}`;
    calls.push({ key, url });
    const reply = routes[key];
    if (!reply) throw new Error(`unexpected ${key}`);
    if (Array.isArray(reply)) {
      const i = Math.min(used[key] ?? 0, reply.length - 1);
      used[key] = (used[key] ?? 0) + 1;
      return reply[i]();
    }
    return reply();
  }));
  return calls;
}

const operator = {
  id: "stf_1", email: "ops@demoshop.sg", name: "Aisha Rahman", role: "merchant_operator",
  role_label: "Merchant operator", merchant: { id: "mer_1", name: "Demo Shop" },
};
const noLinks = { count: 0, page: 1, page_size: 25, data: [] };

beforeEach(() => { document.cookie = "csrftoken=tok123"; });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); window.localStorage.clear(); });

function at(path: string) {
  window.history.pushState({}, "", `${import.meta.env.BASE_URL.replace(/\/$/, "")}${path}`);
  render(<App />);
}

describe("dashboard shell", () => {
  it("shows a test-mode bar until the switch goes to live, and the mode next to the switch", async () => {
    mockFetch({
      "GET /me": () => json(operator),
      "GET /payment-links": () => json(noLinks),
    });
    at("/payment-links");
    expect(await screen.findByText("Test mode: no real money moves")).toBeTruthy();
    // A short word for phones and the long one for wider screens; CSS shows one of them.
    expect(screen.getByText("Test")).toBeTruthy();
    expect(screen.getByText("Test mode")).toBeTruthy();
    await expectAccessible();
    fireEvent.click(screen.getByRole("switch", { name: "Live mode" }));
    await waitFor(() => expect(screen.queryByText("Test mode: no real money moves")).toBeNull());
    expect(screen.getByText("Live")).toBeTruthy();
  });

  it("names each page in the browser tab", async () => {
    mockFetch({
      "GET /me": () => json(operator),
      "GET /payment-links": () => json(noLinks),
    });
    at("/payment-links");
    expect(await screen.findByRole("heading", { level: 1, name: "Payment links" })).toBeTruthy();
    await waitFor(() => expect(document.title).toBe("Payment links · SecurePay"));
  });

  it("says the page is loading while its data is on the way", async () => {
    let answer: (r: Response) => void = () => undefined;
    mockFetch({
      "GET /me": () => json(operator),
      "GET /payment-links": () => new Promise<Response>((resolve) => { answer = resolve; }),
    });
    at("/payment-links");
    // Not the only status on the page: the shell has its own live region for alert counts.
    const loading = await screen.findByText("Loading…");
    expect(loading.closest('[role="status"]')).toBeTruthy();
    answer(json(noLinks));
    expect(await screen.findByText(/No links yet/)).toBeTruthy();
    expect(screen.queryByText("Loading…")).toBeNull();
  });

  it("links to the help centre from the menu", async () => {
    mockFetch({
      "GET /me": () => json(operator),
      "GET /payment-links": () => json(noLinks),
    });
    at("/payment-links");
    fireEvent.click(await screen.findByRole("button", { name: "Open menu" }));
    // The menu drawer is still opening in jsdom, so its links count as hidden here.
    const help = await screen.findByRole("link", { name: /^Help\b/, hidden: true });
    expect(help.getAttribute("href")).toBe("https://www.securepaysg.me/help");
    expect(help.getAttribute("target")).toBe("_blank");
  });

  it("goes back to sign-in when the session ended during an action", async () => {
    const calls = mockFetch({
      "GET /me": [() => json(operator), unauthorised],
      "GET /payment-links": () => json(noLinks),
      "POST /payment-links": unauthorised,
    });
    at("/payment-links");
    fireEvent.click(await screen.findByRole("button", { name: "New payment link" }));
    fireEvent.change(screen.getByLabelText(/Item/), { target: { value: "Cake" } });
    fireEvent.change(screen.getByLabelText(/Price/), { target: { value: "25" } });
    fireEvent.click(screen.getByRole("button", { name: "Make link" }));
    expect(await screen.findByText("Sign in to the dashboard")).toBeTruthy();
    expect(calls.filter((c) => c.key === "GET /me").length).toBeGreaterThan(1);
  });
});
