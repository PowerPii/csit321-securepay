// Quick jump (v2 UX upgrade, 24 Dec 2026): Ctrl+K (⌘K on a Mac) opens a box that goes to any
// page this person's menu has, or finds a payment by reference, order, email or ID, without
// the mouse. The list is the same menu as the sidebar (menuFor), so a role never sees a page
// it cannot open. Built as an ARIA combobox with a listbox (WAI-ARIA APG pattern).
import { Box, Dialog, InputBase, Typography } from "@mui/material";
import { useEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { useNavigate } from "react-router-dom";
import type { Staff } from "../api/client";

export interface Command { id: string; label: string; hint: string; to: string }

/** Extra shortcuts, by the page they need (the same keys as the menu's `page`). */
const ACTIONS: { label: string; to: string; needs: string }[] = [
  { label: "Take a payment in person", to: "/take-payment", needs: "/take-payment" },
  { label: "Make a payment link", to: "/payment-links", needs: "/payment-links" },
  { label: "Payments waiting to be charged", to: "/payments?status=authorised", needs: "/payments" },
  { label: "Failed payments", to: "/payments?status=declined,blocked", needs: "/payments" },
  { label: "Failed API requests", to: "/api-requests?status=error", needs: "/api-requests" },
  { label: "Set up two-step verification", to: "/two-step", needs: "" },
];

const LOOKS_LIKE_PAYMENT = /^(sp|rf)[\s\-_.]?[0-9a-z]{4}[\s\-_.]?[0-9a-z]{4}$|^pay_[0-9a-z]+$|@/i;

/** Commands for this text: pages and shortcuts whose names contain every word typed, and a
 *  payment search when the text could be a reference, ID or email. */
export function commandsFor(text: string, menu: { to: string; label: string; group: string }[]): Command[] {
  const q = text.trim();
  const words = q.toLowerCase().split(/\s+/).filter(Boolean);
  const match = (label: string) => words.every((w) => label.toLowerCase().includes(w));
  const pages = new Set(menu.map((m) => m.to));
  const found: Command[] = [
    ...menu.filter((m) => match(m.label)).map((m) => ({ id: m.to, label: m.label, hint: m.group, to: m.to })),
    ...ACTIONS.filter((a) => (a.needs === "" || pages.has(a.needs)) && match(a.label))
      .map((a) => ({ id: `a:${a.to}`, label: a.label, hint: "Shortcut", to: a.to })),
  ];
  if (q && pages.has("/payments")) {
    const search = { id: "search", label: `Find payments matching “${q}”`, hint: "Search", to: `/payments?q=${encodeURIComponent(q)}` };
    // Typed like a reference, payment ID or email: the search goes first.
    if (LOOKS_LIKE_PAYMENT.test(q)) found.unshift(search); else found.push(search);
  }
  return found.slice(0, 12);
}

export function isMac(): boolean {
  return typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent);
}

export function useCommandShortcut(onOpen: () => void) {
  useEffect(() => {
    const onKey = (e: globalThis.KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && !e.altKey && e.key.toLowerCase() === "k") {
        e.preventDefault();
        onOpen();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onOpen]);
}

export function CommandPalette({ open, onClose, staff, menu }: {
  open: boolean; onClose: () => void; staff: Staff;
  menu: { to: string; label: string; group: string }[];
}) {
  const navigate = useNavigate();
  const [text, setText] = useState("");
  const [active, setActive] = useState(0);
  const input = useRef<HTMLInputElement>(null);
  const items = useMemo(() => commandsFor(text, menu), [text, menu]);
  useEffect(() => { if (open) { setText(""); setActive(0); } }, [open]);
  useEffect(() => { setActive(0); }, [text]);
  const go = (c: Command | undefined) => {
    if (!c) return;
    onClose();
    navigate(c.to);
  };
  const onKeyDown = (e: KeyboardEvent) => {
    if (e.key === "ArrowDown") { e.preventDefault(); setActive((i) => Math.min(items.length - 1, i + 1)); }
    else if (e.key === "ArrowUp") { e.preventDefault(); setActive((i) => Math.max(0, i - 1)); }
    else if (e.key === "Enter") { e.preventDefault(); go(items[active]); }
  };
  return (
    <Dialog open={open} onClose={onClose} fullWidth maxWidth="sm" aria-label="Go to"
      TransitionProps={{ onEntered: () => input.current?.focus() }}
      PaperProps={{ sx: { alignSelf: "flex-start", mt: "12vh", borderRadius: 2.5, overflow: "hidden" } }}>
      <Box sx={{ px: 2, py: 1.5, borderBottom: "1px solid #E1E6ED" }}>
        <InputBase fullWidth autoFocus inputRef={input} value={text} onChange={(e) => setText(e.target.value)} onKeyDown={onKeyDown}
          placeholder={`Go to a page, or type a payment reference or email${staff.merchant ? "" : " (all merchants)"}`}
          inputProps={{
            role: "combobox", "aria-expanded": true, "aria-controls": "command-list", "aria-autocomplete": "list",
            "aria-activedescendant": items[active] ? `command-${active}` : undefined, "aria-label": "Go to",
          }}
          sx={{ fontSize: 16 }} />
      </Box>
      <Box component="ul" id="command-list" role="listbox" aria-label="Results"
        sx={{ listStyle: "none", m: 0, p: 1, maxHeight: 360, overflowY: "auto" }}>
        {items.length === 0 && (
          <Typography component="li" role="option" aria-selected={false} aria-disabled="true" variant="body2" color="text.secondary" sx={{ px: 1.5, py: 1 }}>
            Nothing matches. Try a page name like “refund” or “payouts”.
          </Typography>
        )}
        {items.map((c, i) => (
          <Box component="li" key={c.id} id={`command-${i}`} role="option" aria-selected={i === active}
            onMouseEnter={() => setActive(i)} onClick={() => go(c)}
            sx={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 2, px: 1.5, py: 1,
              borderRadius: 1.5, cursor: "pointer", bgcolor: i === active ? "#E8ECF2" : "transparent" }}>
            <Typography variant="body2" fontWeight={i === active ? 600 : 400}>{c.label}</Typography>
            <Typography variant="caption" color="text.secondary">{c.hint}</Typography>
          </Box>
        ))}
      </Box>
      <Box sx={{ px: 2, py: 1, borderTop: "1px solid #E1E6ED", bgcolor: "#F7F9FC" }}>
        <Typography variant="caption" color="text.secondary">↑ ↓ to choose · Enter to open · Esc to close</Typography>
      </Box>
    </Dialog>
  );
}
