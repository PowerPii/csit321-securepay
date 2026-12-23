import { useEffect } from "react";
import { useLocation } from "react-router-dom";
import { SITE_URL } from "../content/site";

const DEFAULT_TITLE = "SecurePay: payments with fraud screening built in";

/** The description in index.html, used by pages that don't give their own. */
export const DEFAULT_DESCRIPTION =
  "SecurePay, a university final-year project: a Singapore payment gateway prototype. Small shops take card and PayNow payments with links and QR codes, no code needed; developers get a signed API with fraud screening built in. Simulated payments only.";

function setMeta(attr: "name" | "property", key: string, content: string) {
  let el = document.head.querySelector<HTMLMetaElement>(`meta[${attr}="${key}"]`);
  if (!el) {
    el = document.createElement("meta");
    el.setAttribute(attr, key);
    document.head.appendChild(el);
  }
  el.setAttribute("content", content);
}

function setCanonical(href: string) {
  let el = document.head.querySelector<HTMLLinkElement>('link[rel="canonical"]');
  if (!el) {
    el = document.createElement("link");
    el.setAttribute("rel", "canonical");
    document.head.appendChild(el);
  }
  el.setAttribute("href", href);
}

/**
 * Sets the page title, meta description, canonical link and og:url (with og:title and
 * og:description) for a single-page app, where index.html carries only the home page's.
 * `noindex` adds robots noindex while the page is shown (the "page not found" page).
 */
export function usePageMeta(title: string, description?: string, options: { noindex?: boolean } = {}) {
  const { pathname } = useLocation();
  const { noindex = false } = options;
  useEffect(() => {
    const desc = description || DEFAULT_DESCRIPTION;
    const path = pathname === "/" ? "/" : pathname.replace(/\/+$/, "");
    const url = `${SITE_URL}${path}`;
    document.title = title ? `${title} · SecurePay` : DEFAULT_TITLE;
    setMeta("name", "description", desc);
    setMeta("property", "og:title", title || "SecurePay");
    setMeta("property", "og:description", desc);
    setMeta("property", "og:url", url);
    setCanonical(url);
  }, [title, description, pathname]);

  useEffect(() => {
    if (!noindex) return;
    const el = document.createElement("meta");
    el.setAttribute("name", "robots");
    el.setAttribute("content", "noindex");
    document.head.appendChild(el);
    return () => el.remove();
  }, [noindex]);
}

/** The title alone, with the default description. */
export function usePageTitle(title: string) {
  usePageMeta(title);
}
