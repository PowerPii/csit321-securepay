// Dashboard shell after the wireframes: grey sidebar with role-based navigation and the
// signed-in user at the bottom, a top bar with payment search and the merchant scope.
// Below the md breakpoint the sidebar becomes a drawer behind a menu button.
import {
  Alert, Box, Button, Dialog, DialogActions, DialogContent, DialogContentText, DialogTitle, Drawer, FormControlLabel, IconButton, InputBase, List, ListItemButton, ListItemText, Paper, Stack, Switch, Typography,
  useMediaQuery, useTheme,
} from "@mui/material";
import { Fragment, useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, Outlet, useLocation, useNavigate } from "react-router-dom";
import { api, post, type Staff } from "../api/client";
import { CAN, useSignOut, useStaff } from "../auth";
import { minSec, useIdleSignOut } from "../idle";
import { ModeProvider, useMode } from "../mode";
import { DEVELOPER_PAGES, isSimpleView, SIMPLE_LABELS } from "../simple";
import { useDisputesToAnswer } from "../routes/Disputes";
import { HELP_HOME } from "../site";
import { ErrorAlert, SrOnly, visuallyHidden } from "./ui";
import { CommandPalette, isMac, useCommandShortcut } from "./CommandPalette";
import { Wordmark } from "./Wordmark";

const SIDEBAR = 232;

type Group = "Payments" | "Developers" | "Fraud" | "Admin";
interface NavItem { to: string; label: string; page: keyof typeof CAN; group: Group }

// Grouped so a long menu scans in three short lists (rebrand, 19 Nov 2026).
const NAV: NavItem[] = [
  { to: "/overview", label: "Overview", page: "payments", group: "Payments" },
  { to: "/sales", label: "Sales", page: "sales", group: "Payments" },
  { to: "/payments", label: "Payments", page: "payments", group: "Payments" },
  { to: "/customers", label: "Customers", page: "customers", group: "Payments" },
  { to: "/take-payment", label: "Take payment", page: "links", group: "Payments" },
  { to: "/payment-links", label: "Payment links", page: "links", group: "Payments" },
  { to: "/balance", label: "Balance", page: "balance", group: "Payments" },
  { to: "/disputes", label: "Disputes", page: "disputes", group: "Payments" },
  { to: "/cards", label: "Issued cards", page: "cards", group: "Payments" },
  { to: "/search", label: "History search", page: "search", group: "Payments" },
  { to: "/merchants", label: "Merchants", page: "merchants", group: "Payments" },
  { to: "/api-keys", label: "API keys", page: "keys", group: "Payments" },
  { to: "/webhooks", label: "Webhooks", page: "webhooks", group: "Payments" },
  { to: "/api-requests", label: "API requests", page: "apirequests", group: "Payments" },
  { to: "/go-live", label: "Go live", page: "golive", group: "Payments" },
  { to: "/reviews", label: "Fraud review", page: "reviews", group: "Fraud" },
  { to: "/alerts", label: "Fraud alerts", page: "alerts", group: "Fraud" },
  { to: "/live-risk", label: "Live risk", page: "stream", group: "Fraud" },
  { to: "/insights", label: "Fraud insights", page: "insights", group: "Fraud" },
  { to: "/reports", label: "Fraud reports", page: "reports", group: "Fraud" },
  { to: "/red-team", label: "Red team", page: "redteam", group: "Fraud" },
  { to: "/models", label: "Fraud models", page: "models", group: "Fraud" },
  { to: "/blocklist", label: "Block list", page: "blocklist", group: "Fraud" },
  { to: "/rules", label: "Fraud rules", page: "rules", group: "Fraud" },
  { to: "/accounts", label: "Accounts", page: "accounts", group: "Admin" },
  { to: "/limits", label: "Limits", page: "limits", group: "Admin" },
  { to: "/audit", label: "Audit log", page: "audit", group: "Admin" },
  { to: "/security", label: "Security alerts", page: "security", group: "Admin" },
  { to: "/integrity", label: "Integrity and keys", page: "integrity", group: "Admin" },
  { to: "/network", label: "Network health", page: "network", group: "Admin" },
];

/** v2: personal sellers take payments with links and QR codes only, so they have no API keys
 * or webhooks pages. */
function hiddenFor(staff: Staff, page: keyof typeof CAN): boolean {
  return staff.merchant?.seller_type === "personal" && (page === "keys" || page === "webhooks" || page === "apirequests");
}

/** NFR-PER-03: a new fraud alert shows on the dashboard within 10 seconds (polled every 5). */
function useUnreadAlerts(enabled: boolean): number {
  const unread = useQuery({
    queryKey: ["alerts-unread"],
    queryFn: () => api<{ unread: number; latest_at: string | null }>("/alerts/unread"),
    enabled,
    refetchInterval: 5_000,
    refetchIntervalInBackground: true,
  });
  return unread.data?.unread ?? 0;
}

/** FR-ADM-08 / NFR-PER-03: open security alerts for administrators, polled every 5 s. */
function useOpenSecurityAlerts(enabled: boolean): number {
  const open = useQuery({
    queryKey: ["security-open"],
    queryFn: () => api<{ open: number; latest_at: string | null }>("/security/alerts/open-count"),
    enabled,
    refetchInterval: 5_000,
    refetchIntervalInBackground: true,
  });
  return open.data?.open ?? 0;
}

function Count({ n }: { n: number }) {
  return (
    <Box component="span" aria-hidden="true"
      sx={{ ml: 1, px: 0.9, minWidth: 22, height: 22, borderRadius: 11, bgcolor: "#C2333B", color: "#fff",
        fontSize: 12, fontWeight: 700, display: "inline-flex", alignItems: "center", justifyContent: "center" }}>
      {n > 99 ? "99+" : n}
    </Box>
  );
}

/** v2: which mode's payments, balance and payouts the pages show (top bar, so it is there on
 *  phones too). */
function ModeSwitch() {
  const { mode, setMode } = useMode();
  const live = mode === "live";
  return (
    <FormControlLabel
      sx={{ m: 0, gap: 0.5, flexShrink: 0, whiteSpace: "nowrap" }}
      title="Live and test keep separate payments, balances and keys."
      control={<Switch size="small" checked={live} inputProps={{ role: "switch", "aria-label": "Live mode" }} onChange={(e) => setMode(e.target.checked ? "live" : "test")} />}
      label={
        // Short on phones, so the mode is still visible next to the switch.
        <Typography variant="body2" fontWeight={600} aria-hidden="true" component="span">
          <Box component="span" sx={{ display: { xs: "inline", sm: "none" } }}>{live ? "Live" : "Test"}</Box>
          <Box component="span" sx={{ display: { xs: "none", sm: "inline" } }}>{live ? "Live mode" : "Test mode"}</Box>
        </Typography>
      }
    />
  );
}

/** The menu for this person. v2 simple seller view: an operator's developer pages move to a
 *  Developers group at the end, and leave the menu until developer tools are on. */
export function menuFor(staff: Staff): NavItem[] {
  const operator = staff.role === "merchant_operator";
  const simple = isSimpleView(staff);
  const dev = (n: NavItem) => (operator ? DEVELOPER_PAGES.indexOf(n.to) : -1);
  return NAV.filter((n) => CAN[n.page].includes(staff.role) && !hiddenFor(staff, n.page))
    .filter((n) => !(simple && dev(n) >= 0))
    .map((n) => ({
      ...n,
      label: simple ? SIMPLE_LABELS[n.to] ?? n.label : n.label,
      group: dev(n) >= 0 ? "Developers" as const : n.group,
    }))
    .map((n, i) => ({ n, i }))
    .sort((a, b) => (dev(a.n) >= 0 ? 1000 + dev(a.n) : a.i) - (dev(b.n) >= 0 ? 1000 + dev(b.n) : b.i))
    .map(({ n }) => n);
}

/** v2 simple seller view: an operator turns the developer pages on or off for themselves. */
function DeveloperToolsSwitch() {
  const staff = useStaff();
  const client = useQueryClient();
  const change = useMutation({
    mutationFn: (on: boolean) => post<Staff>("/me/developer-tools", { on }),
    onSuccess: (me) => client.setQueryData(["me"], me),
  });
  if (staff.role !== "merchant_operator") return null;
  const on = staff.developer_tools !== false;
  return (
    <Box mb={1}>
      <FormControlLabel
        sx={{ m: 0, gap: 1 }}
        control={<Switch size="small" checked={on} disabled={change.isPending}
          inputProps={{ role: "switch", "aria-describedby": "developer-tools-help" }}
          onChange={(e) => change.mutate(e.target.checked)} />}
        label={<Typography variant="body2" fontWeight={600}>Developer tools</Typography>}
      />
      <Typography id="developer-tools-help" variant="caption" color="text.secondary" display="block">
        API keys, webhooks and issued cards, for a website built by a developer.
      </Typography>
      <ErrorAlert error={change.error} />
    </Box>
  );
}

function Sidebar({ onNavigate }: { onNavigate?: () => void }) {
  const staff = useStaff();
  const location = useLocation();
  const signOut = useSignOut();
  const unread = useUnreadAlerts(CAN.alerts.includes(staff.role));
  const security = useOpenSecurityAlerts(CAN.security.includes(staff.role));
  const disputes = useDisputesToAnswer(CAN.disputes.includes(staff.role));
  return (
    <Stack component="aside" aria-label="Sidebar" sx={{ width: SIDEBAR, height: "100%", bgcolor: "#ECEFF4", p: 2.5, boxSizing: "border-box" }}>
      <Wordmark />
      <Typography variant="body2" color="text.secondary" mt={0.5} mb={3}>Dashboard</Typography>
      <List component="nav" aria-label="Main" disablePadding sx={{ flexGrow: 1 }}>
        {menuFor(staff).map((n, i, shown) => {
          const active = location.pathname.startsWith(n.to);
          const groupStart = i === 0 || shown[i - 1].group !== n.group;
          return (
            <Fragment key={n.to}>
            {groupStart && (
              <Typography component="p" variant="caption"
                sx={{ display: "block", color: "text.secondary", fontWeight: 600, fontSize: 12.5, px: 2, mt: i === 0 ? 0 : 2, mb: 0.5 }}>
                {n.group}
              </Typography>
            )}
            <ListItemButton
              component={Link}
              to={n.to}
              onClick={onNavigate}
              selected={active}
              sx={{ borderRadius: 1.5, mb: 0.25, py: 0.6, "&.Mui-selected": { bgcolor: "#DCE2EA", fontWeight: 600 } }}
            >
              <ListItemText primary={n.label} primaryTypographyProps={{ fontWeight: active ? 600 : 400 }} />
              {n.page === "alerts" && unread > 0 && <><Count n={unread} /><SrOnly>, {unread} unread</SrOnly></>}
              {n.page === "security" && security > 0 && <><Count n={security} /><SrOnly>, {security} open</SrOnly></>}
              {n.page === "disputes" && disputes > 0 && <><Count n={disputes} /><SrOnly>, {disputes} need{disputes === 1 ? "s" : ""} your answer</SrOnly></>}
            </ListItemButton>
            </Fragment>
          );
        })}
      </List>
      <Paper sx={{ p: 1.5, bgcolor: "transparent" }}>
        <DeveloperToolsSwitch />
        <Typography fontWeight={600} variant="body2" noWrap title={staff.email}>{staff.name}</Typography>
        <Typography variant="body2" color="text.secondary">{staff.role_label}</Typography>
        <Stack alignItems="flex-start" mt={0.5}>
          <Button size="small" component={Link} to="/two-step" onClick={onNavigate} sx={{ px: 0, minWidth: 0 }}>
            Two-step verification
          </Button>
          <Button size="small" component="a" href={HELP_HOME} target="_blank" rel="noopener noreferrer"
            sx={{ px: 0, minWidth: 0 }}>
            Help<SrOnly> (opens in a new tab)</SrOnly>
          </Button>
          <Button size="small" onClick={() => signOut()} sx={{ px: 0, minWidth: 0 }}>Sign out</Button>
        </Stack>
      </Paper>
    </Stack>
  );
}

function SearchBox() {
  const navigate = useNavigate();
  const staff = useStaff();
  const [q, setQ] = useState("");
  const [palette, setPalette] = useState(false);
  const openPalette = useCallback(() => setPalette(true), []);
  useCommandShortcut(openPalette);
  const menu = menuFor(staff);
  const submit = (e: FormEvent) => {
    e.preventDefault();
    navigate(`/payments?q=${encodeURIComponent(q.trim())}`);
  };
  return (
    <>
      <Paper component="form" onSubmit={submit} role="search"
        sx={{ px: 1.5, py: 0.5, width: { xs: "100%", sm: 360 }, display: "flex", alignItems: "center", gap: 1 }}>
        <InputBase
          fullWidth
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="Search payment reference, order or email"
          inputProps={{ "aria-label": "Search payments" }}
          sx={{ fontSize: 14 }}
        />
        {/* v2 UX upgrade: quick jump to any page (Ctrl+K / ⌘K). Hidden on phones, which have no keyboard shortcut. */}
        <Box component="button" type="button" onClick={openPalette} title="Go to any page"
          aria-label={`Go to any page (${isMac() ? "Command" : "Control"} K)`}
          sx={{ display: { xs: "none", sm: "inline-flex" }, flexShrink: 0, alignItems: "center", border: "1px solid #C9D1DC",
            borderRadius: 1, px: 0.75, py: 0.1, bgcolor: "#F7F9FC", color: "#4A5568", font: "inherit", fontSize: 12,
            cursor: "pointer", "&:hover": { bgcolor: "#E8ECF2" }, "&:focus-visible": { outline: "2px solid #13243F", outlineOffset: 1 } }}>
          {isMac() ? "⌘K" : "Ctrl K"}
        </Box>
      </Paper>
      <CommandPalette open={palette} onClose={() => setPalette(false)} staff={staff} menu={menu} />
    </>
  );
}

/** Top-bar link to new fraud alerts, so they show on every screen width (the sidebar is a
 *  drawer on phones). */
function AlertsLink() {
  const staff = useStaff();
  const unread = useUnreadAlerts(CAN.alerts.includes(staff.role));
  if (!unread) return null;
  return (
    <Button component={Link} to="/alerts" size="small" variant="contained"
      aria-label={`${unread} unread fraud alert${unread === 1 ? "" : "s"}`} sx={{ whiteSpace: "nowrap", flexShrink: 0 }}>
      {unread > 99 ? "99+" : unread} new alert{unread === 1 ? "" : "s"}
    </Button>
  );
}

/** Top-bar link to open security alerts (administrators). */
function SecurityLink() {
  const staff = useStaff();
  const open = useOpenSecurityAlerts(CAN.security.includes(staff.role));
  if (!open) return null;
  return (
    <Button component={Link} to="/security" size="small" variant="outlined"
      aria-label={`${open} open security alert${open === 1 ? "" : "s"}`} sx={{ whiteSpace: "nowrap", flexShrink: 0 }}>
      {open > 99 ? "99+" : open} security alert{open === 1 ? "" : "s"}
    </Button>
  );
}

/** Says new alerts out loud for screen-reader users: the top-bar buttons appear without focus
 *  moving to them, so a polite live region that is always on the page announces the counts. */
function AlertAnnouncer() {
  const staff = useStaff();
  const unread = useUnreadAlerts(CAN.alerts.includes(staff.role));
  const open = useOpenSecurityAlerts(CAN.security.includes(staff.role));
  const parts = [
    unread ? `${unread} unread fraud alert${unread === 1 ? "" : "s"}` : "",
    open ? `${open} open security alert${open === 1 ? "" : "s"}` : "",
  ].filter(Boolean);
  return <Box role="status" sx={visuallyHidden}>{parts.join(". ")}</Box>;
}

/** FR-ACC-10: warn at 13 idle minutes, sign out at 15 (the server's session limit). */
function IdleWarning() {
  const staff = useStaff();
  const signOut = useSignOut();
  const keepAlive = useCallback(() => { api("/me").catch(() => undefined); }, []);
  const onEnd = useCallback(() => { signOut("idle"); }, [signOut]);
  const { warning, secondsLeft, stay } = useIdleSignOut({
    enabled: true,
    warnMinutes: staff.idle_warning_minutes ?? 13,
    endMinutes: staff.idle_minutes ?? 15,
    keepAlive,
    onEnd,
  });
  return (
    <Dialog open={warning} aria-labelledby="idle-title" aria-describedby="idle-text">
      <DialogTitle id="idle-title">Are you still there?</DialogTitle>
      <DialogContent>
        <DialogContentText id="idle-text">
          You will be signed out in {minSec(secondsLeft)} because of inactivity.
        </DialogContentText>
      </DialogContent>
      <DialogActions>
        <Button onClick={() => signOut()}>Sign out</Button>
        <Button variant="contained" onClick={stay} autoFocus>Stay signed in</Button>
      </DialogActions>
    </Dialog>
  );
}

export default function Layout() {
  return <ModeProvider><Shell /></ModeProvider>;
}

/** v2: a thin bar on every page in test mode, so nobody mistakes test money for real money. */
function TestModeBar() {
  const { mode } = useMode();
  if (mode !== "test") return null;
  return (
    <Box sx={{ bgcolor: "#FFF4D6", color: "#5C4300", borderBottom: "1px solid #F0D58A", px: { xs: 2, md: 3.5 }, py: 0.5 }}>
      <Typography variant="body2" fontWeight={600} fontSize={13}>Test mode: no real money moves</Typography>
    </Box>
  );
}

function Shell() {
  const staff = useStaff();
  const location = useLocation();
  const theme = useTheme();
  const wide = useMediaQuery(theme.breakpoints.up("md"));
  const [open, setOpen] = useState(false);
  const scope = staff.merchant ? `Merchant: ${staff.merchant.name}` : "All merchants (read-only)";
  // After moving to another page, put keyboard and screen-reader focus at the start of the new
  // page's content, as a full page load would (not on the first page shown).
  const mainRef = useRef<HTMLElement>(null);
  const firstPath = useRef(location.pathname);
  useEffect(() => {
    if (location.pathname === firstPath.current) return;
    firstPath.current = "";
    mainRef.current?.focus({ preventScroll: false });
  }, [location.pathname]);
  return (
    <Box sx={{ display: "flex", minHeight: "100vh", bgcolor: "#fff" }}>
      <Box component="a" href="#main"
        onClick={(e: { preventDefault: () => void }) => { e.preventDefault(); mainRef.current?.focus(); }}
        sx={{ ...visuallyHidden, "&:focus": { clip: "auto", width: "auto", height: "auto", margin: 0, zIndex: 2000,
          top: 8, left: 8, px: 2, py: 1, bgcolor: "#13243F", color: "#fff", borderRadius: 1, fontWeight: 600 } }}>
        Skip to content
      </Box>
      {wide ? (
        <Box sx={{ width: SIDEBAR, flexShrink: 0, bgcolor: "#ECEFF4" }}>
          <Box sx={{ position: "sticky", top: 0, height: "100vh" }}>
            <Sidebar />
          </Box>
        </Box>
      ) : (
        <Drawer open={open} onClose={() => setOpen(false)}>
          <Sidebar onNavigate={() => setOpen(false)} />
        </Drawer>
      )}
      <Box sx={{ flexGrow: 1, minWidth: 0 }}>
        <Box component="header">
          <TestModeBar />
          <Stack
            direction="row"
            alignItems="center"
            gap={2}
            sx={{ px: { xs: 2, md: 3.5 }, py: 1.5, borderBottom: 1, borderColor: "divider" }}
          >
            {!wide && (
              <IconButton aria-label="Open menu" onClick={() => setOpen(true)} edge="start">
                <svg width="22" height="22" viewBox="0 0 24 24" aria-hidden="true">
                  <path d="M3 6h18M3 12h18M3 18h18" stroke="#13243F" strokeWidth="2" strokeLinecap="round" />
                </svg>
              </IconButton>
            )}
            <SearchBox />
            <AlertsLink />
            <SecurityLink />
            <Typography variant="body2" sx={{ ml: { xs: 0, sm: "auto" }, display: { xs: "none", sm: "block" } }}>{scope}</Typography>
            <ModeSwitch />
          </Stack>
        </Box>
        <Box component="main" id="main" tabIndex={-1} ref={mainRef}
          sx={{ px: { xs: 2, md: 3.5 }, py: 3, maxWidth: 1240, "&:focus": { outline: "none" } }}>
          {staff.merchant?.status === "pending" && (
            <Alert severity="info" sx={{ mb: 2 }}>
              {staff.merchant.name} is waiting for administrator approval. No API key is issued until then.
            </Alert>
          )}
          {(staff.backup_codes_left ?? 10) <= 2 && !location.pathname.startsWith("/two-step") && (
            <Alert severity="warning" sx={{ mb: 2 }}
              action={<Button color="inherit" size="small" component={Link} to="/two-step">Make codes</Button>}>
              {staff.backup_codes_left === 0
                ? "You have no backup codes for two-step verification."
                : `Only ${staff.backup_codes_left} backup code${staff.backup_codes_left === 1 ? "" : "s"} left.`}{" "}
              Make new ones so you can still sign in if you lose your phone.
            </Alert>
          )}
          <Outlet />
        </Box>
        <IdleWarning />
        <AlertAnnouncer />
      </Box>
    </Box>
  );
}
