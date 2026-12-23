// The public website's CI journey (completion audit, 19 Nov 2026, section 3). It walks the
// routes a first-time visitor uses (home -> developers quickstart -> API reference, the status
// page, the legal pages, a wrong link and the contact page) and checks the fixes from the audit
// stay fixed. Every route is also scanned with axe-core against WCAG 2.2 A and AA. jsdom draws
// nothing, so colour contrast and phone width are checked in a real browser instead
// (docs/test-report/ACCESSIBILITY.md, "Public website").
import { CssBaseline, ThemeProvider } from "@mui/material";
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import axe from "axe-core";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { MemoryRouter } from "react-router-dom";
import App from "./App";
import { countWord, ENDPOINTS } from "./content/apiReference";
import { HELP_ARTICLES, HELP_BY_SLUG, HELP_FACTS } from "./content/help";
import { REGISTER_URL, SITE_URL } from "./content/site";
import { headlineFor } from "./pages/Status";
import { theme } from "./theme";

function visit(path: string) {
  return render(
    <ThemeProvider theme={theme}>
      <CssBaseline />
      <MemoryRouter initialEntries={[path]}>
        <App />
      </MemoryRouter>
    </ThemeProvider>,
  );
}

async function expectNoAxeViolations() {
  const result = await axe.run(document.body, {
    runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"] },
    rules: { "color-contrast": { enabled: false } }, // needs a real renderer
  });
  expect(result.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`)).toEqual([]);
}

const NOW = Date.parse("2026-11-19T10:00:00Z");
const part = (id: string, status: "operational" | "outage" | "unknown") => ({
  id, name: id, description: `${id} part`, status, uptime: status === "unknown" ? null : 100, days: [],
});
function statusData(over: Record<string, unknown> = {}) {
  return {
    status: "operational", updated_at: new Date(NOW).toISOString(), checked_at: new Date(NOW - 120_000).toISOString(),
    notice: "", time_zone: "Asia/Singapore", check_every_minutes: 5, history_days: 90, incident_days: 14,
    measured_since: "2026-11-19T00:00:00Z", incidents: [],
    components: ["api", "database", "worker", "network", "shop"].map((id) => part(id, "operational")),
    ...over,
  };
}
const measures = (over: Record<string, unknown> = {}) => ({
  environment: "gateway.securepaysg.me",
  window: { start: "2026-11-18T10:00:00Z", end: "2026-11-19T10:00:00Z", hours: 24, settle_minutes: 10 },
  population: "every payment",
  checkout_time: { definition: "", count: 42, p50_ms: 120, p95_ms: 410 },
  definite_answers: {
    definition: "", eligible: 50, answered: 48, percent: 96,
    breakdown: { approved: 40, declined: 3, expected_block: 5, screening_unavailable: 2, not_processed: 0, other_block: 0, unfinished: 0, waiting_on_customer: 1 },
    excluded: { waiting_on_customer: 1, too_recent: 4 },
  },
  screening_unavailable: { definition: "", count: 2 },
  oldest_outstanding: { definition: "", operations_open: 0, operation_age_seconds: null, webhooks_waiting: 1, webhook_age_seconds: 95 },
  ...over,
});
const json = (data: unknown) => new Response(JSON.stringify(data), { status: 200, headers: { "Content-Type": "application/json" } });

beforeAll(() => {
  window.scrollTo = () => {}; // jsdom has no layout; the app scrolls to the top on each page
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

describe("first-time developer journey", () => {
  it("goes from the home page to the quickstart and on to the API reference", async () => {
    visit("/");
    expect(await screen.findByRole("heading", { level: 1 })).toBeTruthy();
    await expectNoAxeViolations();

    const [toDevelopers] = screen.getAllByRole("link", { name: /developers/i });
    fireEvent.click(toDevelopers);
    expect(await screen.findByRole("heading", { level: 1, name: /build against a small, strict api/i })).toBeTruthy();
    const quickstart = screen.getByRole("heading", { name: "Quickstart" });
    expect(quickstart.closest("section, [id]")?.getAttribute("id")).toBe("quickstart");
    await expectNoAxeViolations();

    const [toReference] = screen.getAllByRole("link", { name: /api reference/i });
    fireEvent.click(toReference);
    expect(await screen.findByRole("heading", { level: 1, name: /merchant api v1/i })).toBeTruthy();
    await expectNoAxeViolations();
  });
});

// Every route in App.tsx, each with a page heading and an axe scan. The status and contact
// pages also have their own tests below; the status page is shown here before its first answer.
const ROUTES = [
  "/", "/product", "/developers", "/developers/api", "/developers/api/explorer", "/security", "/pricing", "/about",
  "/project", "/contact", "/status", "/privacy", "/terms", "/seller-terms", "/refund-policy", "/help",
  `/help/${HELP_ARTICLES[0].slug}`, "/no-such-page",
];

describe("every page", () => {
  for (const path of ROUTES) {
    it(`${path}: has one page heading and passes axe`, async () => {
      vi.stubGlobal("fetch", vi.fn(() => new Promise(() => {})));
      visit(path);
      await screen.findByRole("heading", { level: 1 });
      expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
      await expectNoAxeViolations();
    });
  }
});

describe("small shop journey", () => {
  it("goes from the home page's section for shops to the getting-started article and the sign-up page", async () => {
    visit("/");
    const heading = await screen.findByRole("heading", { level: 2, name: "For shops with no IT team" });
    const section = within(heading.closest("section")!);
    expect(section.getByRole("link", { name: /start selling/i }).getAttribute("href")).toBe(REGISTER_URL);
    expect(heading.closest("section")!.textContent).toContain(`up to ${HELP_FACTS.personalCap} a month`);
    // The header's main call to action is the sign-up page; a demo is the second choice. (Some
    // header buttons are hidden at some widths, so hidden ones are counted too.)
    const banner = within(screen.getByRole("banner", { hidden: true }));
    expect(banner.getByRole("link", { name: /start free/i, hidden: true }).getAttribute("href")).toBe(REGISTER_URL);
    expect(banner.getByRole("link", { name: /ask for a demo/i, hidden: true }).getAttribute("href")).toBe("/contact");

    fireEvent.click(section.getByRole("link", { name: /how to get started/i }));
    expect(await screen.findByRole("heading", { level: 1, name: "Get started with SecurePay" })).toBeTruthy();
    expect(within(screen.getByRole("main")).getByRole("link", { name: "Sign up" }).getAttribute("href")).toBe(REGISTER_URL);
  });

  it("the help centre offers the sign-up page and the getting-started article", async () => {
    visit("/help");
    await screen.findByRole("heading", { level: 1, name: "How can we help?" });
    const main = within(screen.getByRole("main"));
    expect(main.getByRole("link", { name: /start selling/i }).getAttribute("href")).toBe(REGISTER_URL);
    expect(main.getByRole("link", { name: "New here? Get started" }).getAttribute("href")).toBe("/help/getting-started");
  });
});

describe("pricing", () => {
  it("quotes the gateway's own figures and starts the free plan at sign-up", async () => {
    visit("/pricing");
    await screen.findByRole("heading", { level: 1, name: "Example pricing" });
    expect(screen.getByText(/Illustrative only\./)).toBeTruthy();
    const fees = within(screen.getByRole("region", { name: "What each part costs" }));
    expect(fees.getByText("A card payment").closest("tr")!.textContent).toContain(HELP_FACTS.fee);
    expect(fees.getByText("A dispute").closest("tr")!.textContent).toContain(HELP_FACTS.disputeFee);
    expect(fees.getByText(/Personal sellers/).closest("tr")!.textContent).toContain(HELP_FACTS.personalCap);
    expect(within(screen.getByRole("main")).getByRole("link", { name: "Start free in test mode" }).getAttribute("href")).toBe(REGISTER_URL);
  });
});

describe("API reference", () => {
  it("counts its endpoints from the data and lists every one in the menu", async () => {
    visit("/developers/api");
    await screen.findByRole("heading", { level: 1, name: /merchant api v1/i });
    expect(screen.getByText(new RegExp(`^${countWord(ENDPOINTS.length)} endpoints`))).toBeTruthy();
    const menu = screen.getByRole("navigation", { name: "Documentation", hidden: true }); // hidden on phones
    for (const e of ENDPOINTS) expect(menu.querySelector(`a[href="/developers/api#${e.id}"]`)).toBeTruthy();
  });
});

describe("page meta", () => {
  it("sets the description, canonical link and og:url for each page", async () => {
    visit("/pricing");
    await screen.findByRole("heading", { level: 1, name: "Example pricing" });
    expect(document.title).toBe("Pricing · SecurePay");
    expect(document.querySelector('link[rel="canonical"]')!.getAttribute("href")).toBe(`${SITE_URL}/pricing`);
    expect(document.querySelector('meta[property="og:url"]')!.getAttribute("content")).toBe(`${SITE_URL}/pricing`);
    expect(document.querySelector('meta[name="description"]')!.getAttribute("content")).toContain(HELP_FACTS.fee);
  });

  it("asks search engines not to index a wrong link, and only while it is shown", async () => {
    visit("/no-such-page");
    await screen.findByRole("heading", { level: 1, name: /doesn’t exist/ });
    expect(document.querySelector('meta[name="robots"]')!.getAttribute("content")).toBe("noindex");
    cleanup();
    expect(document.querySelector('meta[name="robots"]')).toBeNull();
    visit("/");
    await screen.findByRole("heading", { level: 1 });
    expect(document.querySelector('link[rel="canonical"]')!.getAttribute("href")).toBe(`${SITE_URL}/`);
    expect(document.querySelector('meta[name="robots"]')).toBeNull();
  });
});

describe("status page", () => {
  it("says it is checking before the first answer, never 'operational'", async () => {
    vi.stubGlobal("fetch", vi.fn(() => new Promise(() => {})));
    visit("/status");
    const status = await screen.findByRole("status");
    expect(status.textContent).toContain("Checking status");
    expect(document.body.textContent).not.toContain("All systems operational");
    await expectNoAxeViolations();
  });

  it("shows when it last checked, and the healthy headline only with fresh checks of every part", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json(statusData({ updated_at: new Date().toISOString(), checked_at: new Date().toISOString() }))));
    visit("/status");
    expect(await screen.findByText("All systems operational")).toBeTruthy();
    expect(screen.getByText(/Last checked/)).toBeTruthy();
    await expectNoAxeViolations();
  });

  it("shows each payment measure with its denominator, window and environment", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json(statusData({ measures: measures() }))));
    visit("/status");
    const section = within(await screen.findByRole("region", { name: "What payments experienced" }));
    expect(section.getByText("Environment: gateway.securepaysg.me")).toBeTruthy();
    expect(section.getByText(/Last 24 h to/, { selector: "span" })).toBeTruthy();
    expect(section.getByText("410 ms p95")).toBeTruthy();
    expect(section.getByText(/Out of 42 payments approved without a code/)).toBeTruthy();
    expect(section.getByText("96%")).toBeTruthy();
    expect(section.getAllByText(/Out of 50 eligible payments/)).toHaveLength(2);
    expect(section.getByText("2 payments")).toBeTruthy(); // screening unavailable, on its own
    expect(section.getByText("No calls waiting")).toBeTruthy();
    expect(section.getByText("1 webhook waiting")).toBeTruthy(); // not "Clear" while one waits
    expect(section.getByText(/oldest merchant webhook still to deliver is 1 min old/)).toBeTruthy();
    await expectNoAxeViolations();
  });

  it("gives a median, not a p95, for a handful of payments, and hides the measures when there are none", async () => {
    const few = measures({ checkout_time: { definition: "", count: 3, p50_ms: 1500, p95_ms: 2100 } });
    vi.stubGlobal("fetch", vi.fn(async () => json(statusData({ measures: few }))));
    visit("/status");
    expect(await screen.findByText("1.50 s median")).toBeTruthy();
    expect(screen.queryByText(/p95$/)).toBeNull();
    cleanup();
    vi.stubGlobal("fetch", vi.fn(async () => json(statusData({ measures: null }))));
    visit("/status");
    await screen.findByText(/Last checked/);
    expect(screen.queryByText("What payments experienced")).toBeNull();
  });

  it("keeps 'no recent check' apart from healthy, and old checks apart from fresh ones", () => {
    const data = statusData();
    expect(headlineFor(data as never, false, NOW)).toBe("operational");
    const someUnknown = { ...data, components: [...data.components.slice(1), part("shop", "unknown")] };
    expect(headlineFor(someUnknown as never, false, NOW)).toBe("unknown");
    expect(headlineFor({ ...data, status: "unknown" } as never, false, NOW)).toBe("unknown");
    expect(headlineFor({ ...data, checked_at: new Date(NOW - 60 * 60_000).toISOString() } as never, false, NOW)).toBe("stale");
    // A known outage is shown even when other checks are old.
    expect(headlineFor({ ...data, status: "partial_outage", checked_at: "2026-11-01T00:00:00Z" } as never, false, NOW)).toBe("partial_outage");
    expect(headlineFor(null, false, NOW)).toBe("checking");
    expect(headlineFor(data as never, true, NOW)).toBe("unreachable");
  });

  it("says it can't reach the server when the request fails", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => { throw new TypeError("offline"); }));
    visit("/status");
    expect(await screen.findByText("We can’t reach SecurePay")).toBeTruthy();
  });

  it("never lets an older, slower answer overwrite a newer one", async () => {
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] });
    const replies: ((r: Response) => void)[] = [];
    vi.stubGlobal("fetch", vi.fn(() => new Promise<Response>((resolve) => replies.push(resolve))));
    visit("/status");
    await screen.findByText("Checking status");
    const fresh = new Date().toISOString();
    act(() => vi.advanceTimersByTime(60_000)); // the page asks again every minute
    expect(replies.length).toBe(2);
    await act(async () => replies[1](json(statusData({ updated_at: fresh, checked_at: fresh }))));
    expect(await screen.findByText("All systems operational")).toBeTruthy();
    await act(async () => replies[0](json(statusData({ status: "major_outage", updated_at: fresh, checked_at: fresh }))));
    expect(screen.getByText("All systems operational")).toBeTruthy();
    expect(screen.queryByText("Payments are down")).toBeNull();
  });
});

describe("legal pages", () => {
  for (const [path, title] of [
    ["/privacy", "Privacy policy"],
    ["/terms", "Terms of use"],
    ["/seller-terms", "Seller terms"],
    ["/refund-policy", "Refund policy"],
  ] as const) {
    it(`${title}: links in the text are underlined, not told apart by colour alone`, async () => {
      visit(path);
      await screen.findByRole("heading", { level: 1, name: title });
      const inText = [...document.querySelectorAll<HTMLAnchorElement>("main section[id] p a, main section[id] li a")];
      expect(inText.length).toBeGreaterThan(0);
      // MUI's underline="always" (the theme default since the audit); jsdom does not compute it.
      for (const a of inText) expect(a.className).toContain("MuiLink-underlineAlways");
      await expectNoAxeViolations();
    });
  }

  it("Privacy: every table that scrolls sideways can be reached and scrolled with the keyboard", async () => {
    visit("/privacy");
    await screen.findByRole("heading", { level: 1, name: "Privacy policy" });
    const tables = document.querySelectorAll("main table");
    expect(tables.length).toBeGreaterThanOrEqual(4);
    for (const table of tables) {
      const scroller = table.parentElement!;
      expect(scroller.getAttribute("tabindex")).toBe("0");
      expect(scroller.getAttribute("role")).toBe("region");
      expect(scroller.getAttribute("aria-label")).toBeTruthy();
    }
  });
});

describe("help centre", () => {
  it("lists articles for sellers and shoppers, and each one opens", async () => {
    visit("/help");
    await screen.findByRole("heading", { level: 1, name: "How can we help?" });
    expect(screen.getByRole("heading", { level: 2, name: /sellers/i })).toBeTruthy();
    expect(screen.getByRole("heading", { level: 2, name: /shoppers/i })).toBeTruthy();
    for (const slug of HELP_ARTICLES.map((a) => a.slug)) {
      expect(document.querySelector(`main a[href="/help/${slug}"]`)).toBeTruthy();
    }
    await expectNoAxeViolations();
  });

  for (const article of HELP_ARTICLES) {
    it(`${article.title}: opens, has no dead links inside the site, and passes axe`, async () => {
      visit(`/help/${article.slug}`);
      await screen.findByRole("heading", { level: 1, name: article.title });
      const known = new Set(["/", "/help", "/status", "/contact", "/terms", "/privacy", "/seller-terms", "/refund-policy", "/pricing", "/security", "/developers", "/product", "/about"]);
      for (const a of document.querySelectorAll<HTMLAnchorElement>("main a[href^='/']")) {
        const path = a.getAttribute("href")!.split("#")[0];
        if (path.startsWith("/help/")) expect(HELP_BY_SLUG[path.slice(6)]).toBeTruthy();
        else expect(known.has(path)).toBe(true);
      }
      await expectNoAxeViolations();
    });
  }

  it("an unknown article is a dead end with a way back", async () => {
    visit("/help/no-such-article");
    expect(await screen.findByRole("heading", { level: 1, name: /doesn’t exist/ })).toBeTruthy();
  });

  it("help articles never call the service a test, sandbox or simulation", () => {
    const text = JSON.stringify(HELP_ARTICLES);
    expect(text).not.toMatch(/\b(test mode|sandbox|simulat\w*|demo)\b/i);
  });
});

describe("dead ends", () => {
  it("a wrong link has a page heading and a way to get help", async () => {
    visit("/no-such-page");
    expect(await screen.findByRole("heading", { level: 1, name: /doesn’t exist/ })).toBeTruthy();
    const main = screen.getByRole("main");
    expect(within(main).getByRole("link", { name: /contact the team/i }).getAttribute("href")).toBe("/contact");
    await expectNoAxeViolations();
  });

  it("the contact page never sends a visitor to a private GitHub page", async () => {
    visit("/contact");
    await screen.findByRole("heading", { level: 1, name: "Contact the team" });
    fireEvent.change(screen.getByLabelText(/name/i, { selector: "input" }), { target: { value: "Ada" } });
    fireEvent.change(screen.getByLabelText(/email/i, { selector: "input" }), { target: { value: "ada@example.com" } });
    fireEvent.change(screen.getByLabelText(/message/i), { target: { value: "Hello" } });
    fireEvent.click(screen.getByRole("button", { name: /send message/i }));
    const main = screen.getByRole("main");
    const links = within(main).getAllByRole("link").map((a) => a.getAttribute("href") ?? "");
    expect(links.filter((h) => h.includes("github.com"))).toEqual([]);
    expect(within(main).getByRole("link", { name: /developer guide/i }).getAttribute("href")).toBe("/developers");
    await expectNoAxeViolations();
  });
});
