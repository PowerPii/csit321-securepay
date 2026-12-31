// Where the public website lives, for links from the dashboard to its help centre. A build
// for another site (staging) sets VITE_WEBSITE_URL.
const configured = import.meta.env.VITE_WEBSITE_URL as string | undefined;

export const WEBSITE_URL = (configured || "https://www.securepaysg.me").replace(/\/+$/, "");

/** Help articles the dashboard links to (frontend/website/src/content/help.ts). */
export type HelpSlug = "getting-started" | "payment-links" | "take-payment" | "getting-paid" | "refunds" | "disputes" | "personal-sellers";

export const HELP_HOME = `${WEBSITE_URL}/help`;

export function helpUrl(slug: HelpSlug): string {
  return `${WEBSITE_URL}/help/${slug}`;
}
