// Take payment (v2 small-merchant revision, docs/v2/TAKE-PAYMENT.md): a shop's phone as its till.
// The seller types an amount, the shopper scans the QR code and pays on SecurePay's hosted
// checkout, and this screen says Paid when the gateway does. The sale's ID is in the address,
// so a reload or a locked phone comes back to the same sale.
import { Alert, Box, Button, Paper, Stack, TextField, Typography } from "@mui/material";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, post } from "../api/client";
import { useMode } from "../mode";
import { ErrorAlert, Loading, PageHeader } from "../components/ui";
import { helpUrl } from "../site";
import { money, parseMoney } from "../format";

type SaleStatus = "waiting" | "paying" | "checking" | "paid" | "expired" | "cancelled";
export interface CounterSale {
  id: string; object: "counter_sale"; livemode: boolean; amount: number; currency: "SGD"; note: string | null;
  status: SaleStatus; created_at: string; expires_at: string; url: string | null; qr_svg: string | null;
  last_attempt_failed: boolean; payment: { id: string; reference: string } | null;
}

const MIN = 50; // S$ 0.50, GATEWAY_RULES["MIN_AMOUNT_CENTS"]
const MAX = 1_000_000; // S$ 10,000
const POLL_MS = 2_000;
const RUNNING: SaleStatus[] = ["waiting", "paying", "checking"];
const KEYS = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "00", "0", "back"];

function newKey(): string {
  try {
    return `dash-sale-${crypto.randomUUID()}`;
  } catch {
    return `dash-sale-${Date.now()}-${Math.random().toString(36).slice(2)}`;
  }
}

/** Digits fill from the right, as on a card terminal: 1, 2, 5, 0 is S$ 12.50. */
export function pressKey(cents: number, key: string): number {
  if (key === "back") return Math.floor(cents / 10);
  const next = Number(`${cents}${key}`);
  return next > MAX ? cents : next;
}

function AmountForm({ onMade }: { onMade: (s: CounterSale) => void }) {
  const { mode } = useMode();
  const [cents, setCents] = useState(0);
  const [note, setNote] = useState("");
  const [key, setKey] = useState(newKey);
  const [touched, setTouched] = useState(false);
  const m = useMutation({
    mutationFn: () => api<CounterSale>("/counter-sales", {
      method: "POST", headers: { "Idempotency-Key": key },
      body: JSON.stringify({ amount: cents, note: note.trim(), mode }),
    }),
    onSuccess: onMade,
  });
  // A changed sale is a new request; the same one sent again must not make a second sale.
  const change = (next: () => void) => { next(); setKey(newKey()); setTouched(false); m.reset(); };
  const press = (k: string) => change(() => setCents((c) => pressKey(c, k)));
  const onKeyDown = (e: KeyboardEvent) => {
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    if (/^\d$/.test(e.key)) { e.preventDefault(); press(e.key); }
    if (e.key === "Backspace") { e.preventDefault(); press("back"); }
  };
  const ok = cents >= MIN;
  const submit = (e: FormEvent) => {
    e.preventDefault();
    setTouched(true);
    if (ok && !m.isPending) m.mutate();
  };
  return (
    <Paper component="form" onSubmit={submit} noValidate sx={{ p: { xs: 2, sm: 3 }, maxWidth: 400, mx: "auto" }}>
      <TextField label="Amount (S$)" value={money(cents)} fullWidth autoFocus onKeyDown={onKeyDown}
        // Paste, dictation and other keyboards still work; the on-screen keys do the rest.
        onChange={(e) => { const v = parseMoney(e.target.value); if (v !== null && v <= MAX) change(() => setCents(v)); }}
        error={touched && !ok} helperText={touched && !ok ? "S$ 0.50 to S$ 10,000.00" : " "}
        inputProps={{ inputMode: "none", autoComplete: "off" }}
        sx={{ "& input": { fontSize: 40, fontWeight: 600, textAlign: "center", py: 1.5, fontVariantNumeric: "tabular-nums" } }} />
      <Box role="group" aria-label="Keypad" sx={{ display: "grid", gridTemplateColumns: "repeat(3, 1fr)", gap: 1, mb: 2 }}>
        {KEYS.map((k) => (
          <Button key={k} type="button" variant="outlined" onClick={() => press(k)}
            aria-label={k === "back" ? "Delete last digit" : k}
            sx={{ height: 58, fontSize: 22, borderColor: "divider", touchAction: "manipulation" }}>
            {k === "back" ? "⌫" : k}
          </Button>
        ))}
      </Box>
      <TextField label="What it's for (optional)" value={note} fullWidth
        onChange={(e) => { const v = e.target.value; change(() => setNote(v)); }}
        helperText="The shopper sees this, for example: 2 kaya toast sets" inputProps={{ maxLength: 100 }} />
      <ErrorAlert error={m.error} />
      <Button type="submit" variant="contained" size="large" fullWidth disabled={m.isPending} sx={{ mt: 2, height: 54, fontSize: 17 }}>
        {m.isPending ? "Making the code…" : "Show QR code"}
      </Button>
    </Paper>
  );
}

const WORDS: Record<SaleStatus, { title: string; text: string }> = {
  waiting: { title: "Scan to pay", text: "Ask the shopper to scan with their phone camera. They can pay by PayNow or card." },
  paying: { title: "Shopper is paying", text: "They have scanned the code. Wait for this screen to say Paid." },
  checking: { title: "Checking with the bank", text: "The bank hasn't answered yet. Don't hand anything over until this screen says Paid." },
  paid: { title: "Paid", text: "The shopper has paid. You can hand over their order." },
  expired: { title: "Code expired", text: "Nobody paid in time. No money was taken." },
  cancelled: { title: "Sale cancelled", text: "No money was taken." },
};

function SaleScreen({ id, onNew }: { id: string; onNew: () => void }) {
  const client = useQueryClient();
  const q = useQuery({
    queryKey: ["counter-sale", id],
    queryFn: () => api<CounterSale>(`/counter-sales/${encodeURIComponent(id)}`),
    refetchInterval: (query) => (!query.state.data || RUNNING.includes(query.state.data.status) ? POLL_MS : false),
  });
  const cancel = useMutation({
    mutationFn: () => post<CounterSale>(`/counter-sales/${encodeURIComponent(id)}/cancel`, {}),
    onSuccess: (sale) => client.setQueryData(["counter-sale", id], sale),
    onError: () => client.invalidateQueries({ queryKey: ["counter-sale", id] }), // it moved on: show where to
  });
  const sale = q.data;
  const heading = useRef<HTMLHeadingElement>(null);
  const status = sale?.status;
  useEffect(() => {
    if (status === "paid") client.invalidateQueries({ queryKey: ["payments"] });
    if (status && !RUNNING.includes(status)) heading.current?.focus();
  }, [status, client]);

  if (!sale) {
    return q.error ? <><ErrorAlert error={q.error} /><Button variant="outlined" onClick={onNew}>New sale</Button></> : <Loading />;
  }
  const words = WORDS[sale.status];
  const running = RUNNING.includes(sale.status);
  const paid = sale.status === "paid";
  return (
    <Paper sx={{ p: { xs: 2, sm: 3 }, maxWidth: 400, mx: "auto", textAlign: "center",
      ...(paid && { bgcolor: "#EAF6F0", borderColor: "#1F9D63" }) }}>
      <Stack gap={1.5} alignItems="center">
        {paid && (
          <Box aria-hidden sx={{ width: 84, height: 84, borderRadius: "50%", bgcolor: "#1A7F50", color: "#fff", fontSize: 48,
            fontWeight: 700, display: "grid", placeItems: "center" }}>✓</Box>
        )}
        <Box role="status">
          <Typography ref={heading} tabIndex={-1} variant="h5" component="h2" sx={{ outline: "none" }}>{words.title}</Typography>
        </Box>
        <Typography sx={{ fontSize: 40, fontWeight: 700, lineHeight: 1.1, fontVariantNumeric: "tabular-nums" }}>
          {money(sale.amount)}
        </Typography>
        {sale.note && <Typography sx={{ wordBreak: "break-word" }}>{sale.note}</Typography>}
        {sale.qr_svg && (
          <Box component="img" src={sale.qr_svg} alt={`QR code to pay ${money(sale.amount)}`}
            sx={{ width: "min(100%, 300px)", aspectRatio: "1", bgcolor: "#fff", border: 1, borderColor: "divider", borderRadius: 1 }} />
        )}
        {sale.status === "waiting" && sale.last_attempt_failed && (
          <Alert severity="warning" sx={{ textAlign: "left", width: "100%", boxSizing: "border-box" }}>
            The last try didn't go through. The shopper can scan again.
          </Alert>
        )}
        <Typography color="text.secondary">{words.text}</Typography>
        {paid && sale.payment && <Typography variant="body2">Reference {sale.payment.reference}</Typography>}
        {!sale.livemode && <Typography variant="body2" color="text.secondary">Test mode: no real money moves.</Typography>}
        {/* Still asking every 2 seconds: say so rather than leave an old screen looking current. */}
        {running && q.error && <Alert severity="error">Can't reach SecurePay. Check your connection. We'll keep trying.</Alert>}
        <ErrorAlert error={cancel.error} />
        {running ? (
          <Button color="error" fullWidth size="large" onClick={() => cancel.mutate()}
            disabled={cancel.isPending || sale.status === "checking"}>
            {cancel.isPending ? "Cancelling…" : "Cancel sale"}
          </Button>
        ) : (
          <>
            <Button variant="contained" fullWidth size="large" sx={{ height: 54, fontSize: 17 }} onClick={onNew}>New sale</Button>
            {sale.payment && <Button component={Link} to={`/payments/${sale.payment.id}`}>See payment or refund</Button>}
          </>
        )}
      </Stack>
    </Paper>
  );
}

export function TakePaymentPage() {
  const client = useQueryClient();
  const [params, setParams] = useSearchParams();
  const id = params.get("sale");
  return (
    <>
      <PageHeader title="Take payment" subtitle="Type an amount, and the shopper scans to pay" help={helpUrl("take-payment")} />
      {id ? <SaleScreen key={id} id={id} onNew={() => setParams({})} /> : (
        <AmountForm onMade={(sale) => {
          client.setQueryData(["counter-sale", sale.id], sale);
          setParams({ sale: sale.id });
        }} />
      )}
    </>
  );
}
