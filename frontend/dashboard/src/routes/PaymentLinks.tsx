// Payment links (v2 small-merchant revision, docs/v2/PAYMENT-LINKS.md). A merchant operator
// with no website or developer makes a link for an item and a price, then shares the link or
// its QR code (WhatsApp, Instagram, a printed card at the stall). Each shopper who opens it
// pays on SecurePay's hosted checkout, and SecurePay captures the payment straight away.
import {
  Alert, Box, Button, Dialog, DialogActions, DialogContent, DialogContentText, DialogTitle, Paper, Stack, Table,
  TableBody, TableCell, TableHead, TableRow, TextField, Typography,
} from "@mui/material";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { api, post, query } from "../api/client";
import { useMode } from "../mode";
import { Pagination } from "../components/Pagination";
import { Badge, ErrorAlert, Loading, PageHeader, RowAction, ScrollBox, Section } from "../components/ui";
import { helpUrl } from "../site";
import { money, parseMoney, shortDate } from "../format";

export interface PaymentLink {
  id: string; object: "payment_link"; livemode: boolean; url: string; name: string; description: string | null;
  amount: number; currency: "SGD"; active: boolean; created_at: string; paid_count: number; paid_total: number;
  /** SVG data URI; on the create and detail answers only. */
  qr_svg?: string;
}
interface LinkList { count: number; page: number; page_size: number; data: PaymentLink[] }

const MIN = 50; // S$ 0.50, GATEWAY_RULES["MIN_AMOUNT_CENTS"]
const MAX = 1_000_000; // S$ 10,000

function newKey(): string {
  try {
    return `dash-link-${crypto.randomUUID()}`;
  } catch {
    return `dash-link-${Date.now()}-${Math.random().toString(36).slice(2)}`;
  }
}

/** "Pandan chiffon cake" -> "pandan-chiffon-cake-qr.svg" for the download. */
export function qrFileName(name: string): string {
  const slug = name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 40);
  return `${slug || "payment-link"}-qr.svg`;
}

function Share({ link }: { link: PaymentLink }) {
  const [note, setNote] = useState<"" | "copied" | "failed">("");
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(link.url);
      setNote("copied");
    } catch {
      setNote("failed");
    }
  };
  // On a phone, the share sheet sends the link straight to WhatsApp, Telegram or Instagram.
  const canShare = typeof navigator.share === "function";
  const share = () => {
    navigator.share({ title: link.name, text: `${link.name}, ${money(link.amount)}`, url: link.url })
      .catch(() => undefined); // closed without sharing
  };
  return (
    <Stack gap={2} alignItems="center">
      {link.qr_svg && (
        <Box component="img" src={link.qr_svg} alt={`QR code for ${link.name}`}
          sx={{ width: 220, height: 220, border: "1px solid #DDE2EA", borderRadius: 1 }} />
      )}
      <Paper variant="outlined" sx={{ px: 1.5, py: 1, width: "100%", boxSizing: "border-box" }}>
        <Typography sx={{ fontFamily: "monospace", fontSize: 14, wordBreak: "break-all" }} data-testid="link-url">
          {link.url}
        </Typography>
      </Paper>
      <Stack direction="row" gap={1} flexWrap="wrap" justifyContent="center">
        <Button variant="outlined" onClick={copy}>Copy link</Button>
        {canShare && <Button variant="outlined" onClick={share}>Share</Button>}
        {link.qr_svg && (
          <Button component="a" href={link.qr_svg} download={qrFileName(link.name)} variant="outlined">
            Download QR code
          </Button>
        )}
      </Stack>
      <Typography role="status" variant="body2" color={note === "failed" ? "error" : "text.secondary"} textAlign="center">
        {note === "copied" ? "Link copied" : note === "failed" ? "Couldn't copy: press and hold the link to copy it" : ""}
      </Typography>
    </Stack>
  );
}

function CreateDialog({ open, onClose, onMade }: { open: boolean; onClose: () => void; onMade: (l: PaymentLink) => void }) {
  const client = useQueryClient();
  const { mode } = useMode();
  const [name, setName] = useState("");
  const [price, setPrice] = useState("");
  const [description, setDescription] = useState("");
  const [key, setKey] = useState(newKey);
  const [touched, setTouched] = useState(false);
  const parsed = parseMoney(price);
  const cents = parsed !== null && parsed >= MIN && parsed <= MAX ? parsed : null;
  const nameOk = name.trim().length > 0;
  const m = useMutation({
    mutationFn: () => api<PaymentLink>("/payment-links", {
      method: "POST", headers: { "Idempotency-Key": key },
      body: JSON.stringify({ name: name.trim(), amount: cents, description: description.trim(), mode }),
    }),
  });
  const reset = () => { setName(""); setPrice(""); setDescription(""); setKey(newKey()); setTouched(false); m.reset(); };
  const close = () => { reset(); onClose(); };
  const submit = (e: FormEvent) => {
    e.preventDefault();
    setTouched(true);
    if (cents === null || !nameOk) return;
    m.mutate(undefined, {
      onSuccess: (link) => {
        client.invalidateQueries({ queryKey: ["payment-links"] });
        reset();
        onMade(link);
      },
    });
  };
  return (
    <Dialog open={open} onClose={close} fullWidth maxWidth="xs" aria-labelledby="link-dialog-title">
      <DialogTitle id="link-dialog-title">New payment link</DialogTitle>
      <form onSubmit={submit} noValidate>
        <DialogContent>
          <DialogContentText mb={2}>
            Shoppers see the item and the price, and pay by card or PayNow on SecurePay's checkout. You can share the link as
            often as you like: everyone who opens it pays separately.
          </DialogContentText>
          <Stack gap={2}>
            <TextField label="Item" value={name} onChange={(e) => setName(e.target.value)} required autoFocus
              error={touched && !nameOk} helperText={touched && !nameOk ? "Name what the shopper pays for." : "For example: Pandan chiffon cake"}
              inputProps={{ maxLength: 100 }} />
            <TextField label="Price (S$)" value={price} onChange={(e) => setPrice(e.target.value)} required
              error={touched && cents === null} helperText={touched && cents === null ? "S$ 0.50 to S$ 10,000.00" : " "}
              inputProps={{ inputMode: "decimal" }} />
            <TextField label="Description (optional)" value={description} onChange={(e) => setDescription(e.target.value)}
              inputProps={{ maxLength: 200 }} />
          </Stack>
          <ErrorAlert error={m.error} />
        </DialogContent>
        <DialogActions>
          <Button onClick={close}>Cancel</Button>
          <Button type="submit" variant="contained" disabled={m.isPending}>
            {m.isPending ? "Making…" : "Make link"}
          </Button>
        </DialogActions>
      </form>
    </Dialog>
  );
}

function LinkDialog({ id, made, onClose }: { id: string | null; made: boolean; onClose: () => void }) {
  const client = useQueryClient();
  const q = useQuery({ queryKey: ["payment-link", id], queryFn: () => api<PaymentLink>(`/payment-links/${id}`), enabled: !!id });
  const toggle = useMutation({
    mutationFn: (active: boolean) => post<PaymentLink>(`/payment-links/${id}/active`, { active }),
    onSuccess: (link) => {
      client.setQueryData(["payment-link", id], link);
      client.invalidateQueries({ queryKey: ["payment-links"] });
    },
  });
  const l = q.data;
  return (
    <Dialog open={!!id} onClose={onClose} fullWidth maxWidth="xs" aria-labelledby="link-detail-title">
      <DialogTitle id="link-detail-title">{l ? l.name : "Payment link"}</DialogTitle>
      <DialogContent>
        <ErrorAlert error={q.error ?? toggle.error} />
        {made && <Alert severity="success" sx={{ mb: 2 }}>Your link is ready. Share it or print the QR code.</Alert>}
        {l && (
          <Stack gap={2}>
            <Typography>
              {money(l.amount)}{l.description ? ` · ${l.description}` : ""}
            </Typography>
            {l.active ? <Share link={l} /> : (
              <Alert severity="info">This link is turned off. Shoppers who open it are told you aren't taking payments on it.</Alert>
            )}
            <Typography variant="body2" color="text.secondary">
              Paid {l.paid_count} time{l.paid_count === 1 ? "" : "s"}, {money(l.paid_total)} in all.
              {l.livemode ? "" : " Test mode: use a test card, no real money moves."}
            </Typography>
          </Stack>
        )}
      </DialogContent>
      <DialogActions>
        {l && (
          <Button color={l.active ? "error" : "primary"} disabled={toggle.isPending} onClick={() => toggle.mutate(!l.active)}>
            {l.active ? "Turn off link" : "Turn link back on"}
          </Button>
        )}
        <Button onClick={onClose}>Close</Button>
      </DialogActions>
    </Dialog>
  );
}

export function PaymentLinksPage() {
  const { mode } = useMode();
  // The page number belongs to one mode: switching mode starts again at page 1.
  const [paging, setPaging] = useState({ mode, page: 1 });
  const page = paging.mode === mode ? paging.page : 1;
  const setPage = (next: number) => setPaging({ mode, page: next });
  const [creating, setCreating] = useState(false);
  const [open, setOpen] = useState<{ id: string; made: boolean } | null>(null);
  const client = useQueryClient();
  const list = useQuery({
    queryKey: ["payment-links", mode, page],
    queryFn: () => api<LinkList>(`/payment-links${query({ mode, page })}`),
    placeholderData: keepPreviousData,
  });
  const d = list.data;
  return (
    <>
      <PageHeader title="Payment links"
        subtitle="Sell without a website: share a link or a QR code, and shoppers pay by card or PayNow"
        help={helpUrl("payment-links")}
        action={<Button variant="contained" size="large" onClick={() => setCreating(true)}>New payment link</Button>} />
      <ErrorAlert error={list.error} />
      {list.isPending && <Loading />}
      <Section title={`Links (${mode} mode)`}>
        {d && d.data.length === 0 ? (
          <Typography color="text.secondary">
            No links yet. Make one for something you sell, then send it to a customer or print its QR code.
          </Typography>
        ) : (
          <ScrollBox label="Payment links table, scrolls sideways">
            <Table aria-label="Payment links">
              <TableHead>
                <TableRow>
                  <TableCell>Item</TableCell><TableCell align="right">Price</TableCell>
                  <TableCell align="right">Paid</TableCell><TableCell>Status</TableCell><TableCell>Made</TableCell>
                </TableRow>
              </TableHead>
              <TableBody>
                {d?.data.map((l) => (
                  <TableRow key={l.id} hover>
                    <TableCell>
                      <RowAction onClick={() => setOpen({ id: l.id, made: false })} label={`Open link ${l.name}`}>{l.name}</RowAction>
                    </TableCell>
                    <TableCell align="right">{money(l.amount)}</TableCell>
                    <TableCell align="right">{l.paid_count} · {money(l.paid_total)}</TableCell>
                    <TableCell><Badge label={l.active ? "On" : "Off"} tone={l.active ? "dark" : "neutral"} /></TableCell>
                    <TableCell>{shortDate(l.created_at)}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </ScrollBox>
        )}
        {d && d.count > d.page_size && <Pagination page={page} data={d} onChange={setPage} />}
      </Section>
      <CreateDialog open={creating} onClose={() => setCreating(false)} onMade={(link) => {
        setCreating(false);
        client.setQueryData(["payment-link", link.id], link);
        setOpen({ id: link.id, made: true });
      }} />
      <LinkDialog id={open?.id ?? null} made={open?.made ?? false} onClose={() => setOpen(null)} />
    </>
  );
}
