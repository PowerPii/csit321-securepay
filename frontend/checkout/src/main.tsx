import { StrictMode, Suspense, lazy } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import { linkTokenFromPath } from "./format";
import { focusFirstErrorOnSubmit } from "./ui";
import "@fontsource/schibsted-grotesk/600.css";
import "@fontsource/hanken-grotesk/400.css";
import "@fontsource/hanken-grotesk/500.css";
import "@fontsource/hanken-grotesk/600.css";
import "@fontsource/hanken-grotesk/700.css";
import "./styles.css";

// One bundle, three areas, all served by Caddy from the same build: the hosted checkout
// under /pay/cs_... (and v2 payment links under /pay/l/...), the guest status check (C9) at
// /guest/status, and the customer account pages (C10 to C12) under /account/.
const path = window.location.pathname.replace(/\/$/, "");
const isStatusPage = path === "/guest/status";
const isAccount = path === "/account" || path.startsWith("/account/");
const linkToken = linkTokenFromPath(path);

// The checkout is in the main bundle; the account pages, the status check and payment links
// load only when their address is opened, so a shopper paying downloads less.
const Account = lazy(() => import("./Account"));
const GuestStatus = lazy(() => import("./GuestStatus"));
const LinkPage = lazy(() => import("./LinkPage"));

focusFirstErrorOnSubmit();

const loading = <p className="muted center" role="status">Loading…</p>;

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    {isAccount || isStatusPage || linkToken ? (
      <Suspense fallback={loading}>
        {isAccount ? <Account /> : isStatusPage ? <GuestStatus /> : <LinkPage token={linkToken!} />}
      </Suspense>
    ) : (
      <App />
    )}
  </StrictMode>,
);
