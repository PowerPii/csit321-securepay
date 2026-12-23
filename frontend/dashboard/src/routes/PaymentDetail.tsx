// D4 Payment detail (summary, status history, refunds, webhook deliveries, processor
// operations, fraud decision) with capture / cancel, and D5 Refund as a dialog.
import {
  Accordion, AccordionDetails, AccordionSummary, Alert, Box, Breadcrumbs, Button, Dialog, DialogActions, DialogContent,
  DialogTitle, Link as MuiLink, Paper, Stack, Table, TableBody, TableCell, TableHead, TableRow, TextField, ToggleButton,
  ToggleButtonGroup, Typography,
} from "@mui/material";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import {
  api, ApiError, post, type NetworkHop, type Operation, type PaymentDetail as Detail, type PaymentList, type Refund,
  type ThreeDSecure, type TrailEntry,
} from "../api/client";
import { Badge, ErrorAlert, Row, ScrollBox, Section, SrOnly } from "../components/ui";
import {
  actionLabel, actorLabel, cardLabel, longDate, money, parseMoney, riskLabel, simpleStatusLabel, statusLabel, statusTone,
  timeOnly, titleCase,
} from "../format";
import { useStaff } from "../auth";
import { isSimpleView } from "../simple";
import { AddNote, NoteList } from "../components/ReviewNotes";
import { FraudDecision } from "./FraudDecision";
import { DISPUTE_REASON, DISPUTE_STATUS } from "./Disputes";

function usePayment(id: string) {
  return useQuery({
    queryKey: ["payment", id],
    queryFn: () => api<Detail>(`/payments/${id}`),
    // Pending work (unresolved operation, webhook retries) updates by itself.
    refetchInterval: (q) => (q.state.data?.pending_operation || q.state.data?.status === "unresolved" ? 5_000 : 30_000),
  });
}

/** The payment's row and its time from a Payments list this browser already loaded, if any. */
function lastKnownRow(client: ReturnType<typeof useQueryClient>, id: string) {
  let best: { row: PaymentList["data"][number]; at: string } | null = null;
  for (const [key, list] of client.getQueriesData<PaymentList>({ queryKey: ["payments"] })) {
    const row = list?.data?.find((r) => r.id === id);
    const updated = client.getQueryState(key)?.dataUpdatedAt ?? 0;
    if (row && (!best || updated > Date.parse(best.at))) best = { row, at: new Date(updated).toISOString() };
  }
  return best;
}

function subtitle(p: Detail, simple = false): string {
  if (p.status === "captured") return `${simple ? "Paid" : "Captured"} ${longDate(p.captured_at)}`;
  const parts = [`Created ${longDate(p.created_at)}`];
  if (p.authorisation_expires_at) parts.push(`Auto-cancels if not captured by ${longDate(p.authorisation_expires_at)}`);
  return parts.join(" · ");
}

function Timeline({ p }: { p: Detail }) {
  const pending = p.status === "authorised" && !p.pending_operation;
  return (
    <Section title="Status history">
      <Box component="ul" sx={{ listStyle: "none", m: 0, p: 0 }}>
        {p.timeline.map((e, i) => (
          <Stack component="li" key={i} direction="row" gap={1.5} py={0.6} alignItems="baseline">
            <Box sx={{ width: 8, height: 8, borderRadius: "50%", bgcolor: "#13243F", flexShrink: 0, mt: 0.6 }} />
            <Box flexGrow={1}>
              <Typography variant="body2">
                {actionLabel(e.action)}
                {typeof e.details.amount === "number" && e.action.startsWith("refund") ? ` · ${money(e.details.amount, p.currency)}` : ""}
                {e.action === "review.finding_recorded" && typeof e.details.finding === "string"
                  ? ` · ${titleCase(e.details.finding)}` : ""}
              </Typography>
              <Typography variant="caption" color="text.secondary">{actorLabel(e.actor_type, e.actor)}</Typography>
            </Box>
            <Typography variant="caption" color="text.secondary" title={longDate(e.at)}>{timeOnly(e.at)}</Typography>
          </Stack>
        ))}
        {pending && (
          <Stack component="li" direction="row" gap={1.5} py={0.6} alignItems="baseline">
            <Box sx={{ width: 8, height: 8, borderRadius: "50%", border: "1.5px solid #13243F", flexShrink: 0 }} />
            <Typography variant="body2" flexGrow={1}>Capture or cancel (merchant action)</Typography>
            <Typography variant="caption" color="text.secondary">pending</Typography>
          </Stack>
        )}
      </Box>
    </Section>
  );
}

const TRAIL_KIND: Record<TrailEntry["kind"], string> = {
  payment: "Payment", screening: "Screening", operation: "Processor", refund: "Refund", webhook: "Webhook",
  email: "Email", audit: "Audit",
};

/** FR-TXN-16: everything about the payment under one correlation ID, oldest first. */
function FullTimeline({ p }: { p: Detail }) {
  const [open, setOpen] = useState(false);
  const rows = open ? p.trail : p.trail.slice(-8);
  return (
    <Section title="Full timeline" action={
      p.trail.length > 8 ? <Button size="small" onClick={() => setOpen(!open)}>{open ? "Show latest" : `Show all ${p.trail.length}`}</Button> : undefined
    }>
      <Typography variant="caption" color="text.secondary" display="block" mb={1}>
        Correlation ID <Box component="span" sx={{ fontFamily: "monospace" }}>{p.correlation_id}</Box>: screening, processor
        operations, refunds, notifications and audit entries for this payment.
      </Typography>
      <ScrollBox label="Full timeline table">
      <Table size="small" aria-label="Full timeline">
        <TableBody>
          {rows.map((r) => (
            <TableRow key={`${r.kind}-${r.id}`}>
              <TableCell sx={{ whiteSpace: "nowrap", width: 1 }} title={longDate(r.at)}>{timeOnly(r.at)}</TableCell>
              <TableCell sx={{ width: 1 }}><Badge label={TRAIL_KIND[r.kind]} /></TableCell>
              <TableCell sx={{ wordBreak: "break-word", minWidth: 120 }}>
                <Typography variant="body2">{r.kind === "audit" ? actionLabel(r.title) : r.title}</Typography>
                {(r.detail || r.request_id) && (
                  <Typography variant="caption" color="text.secondary">
                    {[r.detail, r.request_id && `request ${r.request_id}`].filter(Boolean).join(" · ")}
                  </Typography>
                )}
              </TableCell>
              <TableCell align="right">{r.status ? titleCase(r.status) : ""}</TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
      </ScrollBox>
    </Section>
  );
}

/** v2 chargebacks: the shopper's bank took this payment back. */
function Disputed({ p }: { p: Detail }) {
  return (
    <Section title="Dispute" action={<Button size="small" component={Link} to="/disputes">Disputes</Button>}>
      {p.disputes!.map((d) => (
        <Box key={d.id}>
          <Row label="Status" value={<Badge label={DISPUTE_STATUS[d.status]} tone={d.status === "needs_response" ? "dark" : "neutral"} />} />
          <Row label="Taken back" value={`${money(d.amount)} plus a ${money(d.fee)} dispute fee`} />
          <Row label="Reason" value={DISPUTE_REASON[d.reason]} />
        </Box>
      ))}
    </Section>
  );
}

function Webhooks({ p }: { p: Detail }) {
  if (!p.webhooks.length) return null;
  return (
    <Section title="Webhook deliveries">
      <ScrollBox label="Webhook deliveries table">
        <Table size="small">
          <TableHead>
            <TableRow><TableCell>Event</TableCell><TableCell>Seq</TableCell><TableCell>Result</TableCell><TableCell>Attempts</TableCell></TableRow>
          </TableHead>
          <TableBody>
            {p.webhooks.map((w) => (
              <TableRow key={w.id}>
                <TableCell>{w.type}</TableCell>
                <TableCell>{w.sequence}</TableCell>
                <TableCell>
                  <Badge label={w.status === "delivered" ? `Delivered · ${w.last_http_status ?? 200}`
                    : w.status === "undelivered" ? "Undelivered"
                    : w.attempts ? `Retrying · ${w.last_http_status ?? w.last_error ?? "error"}` : "Queued"} />
                </TableCell>
                <TableCell>{w.attempts}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </ScrollBox>
    </Section>
  );
}

function Refunds({ refunds, refundable, currency }: { refunds: Refund[]; refundable: number; currency: string }) {
  return (
    <Section title="Refunds">
      {refunds.length ? (
        <ScrollBox label="Refunds table">
          <Table size="small">
            <TableHead>
              <TableRow><TableCell>Refund</TableCell><TableCell>Created</TableCell><TableCell align="right">Amount</TableCell><TableCell>Status</TableCell><TableCell>Reason</TableCell></TableRow>
            </TableHead>
            <TableBody>
              {refunds.map((r) => (
                <TableRow key={r.id}>
                  <TableCell>{r.reference}</TableCell>
                  <TableCell>{longDate(r.created_at)}</TableCell>
                  <TableCell align="right">{money(r.amount, currency)}</TableCell>
                  <TableCell><Badge label={titleCase(r.status)} tone={r.status === "completed" ? "dark" : "neutral"} /></TableCell>
                  <TableCell>{r.reason ?? r.failure_reason ?? ""}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </ScrollBox>
      ) : <Typography variant="body2" color="text.secondary">No refunds yet.</Typography>}
      <Stack direction="row" justifyContent="space-between" mt={1.5}>
        <Typography variant="body2" color="text.secondary">Refundable balance</Typography>
        <Typography variant="body2" fontWeight={700}>{money(refundable, currency)}</Typography>
      </Stack>
    </Section>
  );
}

// v2 network split: each operation's path acquirer -> switch -> issuer, with the ISO 8583
// message types and how long each node took (its time includes the nodes after it).
const NODE_LABEL: Record<NetworkHop["node"], string> = {
  acquirer: "Acquirer", switch: "SecurePay Switch", issuer: "Kopi Bank",
};

function NetworkPath({ o, currency }: { o: Operation; currency: string }) {
  const net = o.network!;
  const approved = net.response_code === "00";
  return (
    <Box component="li" sx={{ py: 1.25, borderTop: "1px solid #E8ECF2", "&:first-of-type": { borderTop: "none" } }}>
      <Stack direction="row" gap={1} alignItems="center" flexWrap="wrap" mb={0.75}>
        <Typography variant="body2" fontWeight={700}>{titleCase(o.type)} · {money(o.amount, currency)}</Typography>
        <Badge label={`${net.response_code} ${net.response_text}`} tone={approved ? "dark" : "neutral"} />
        {net.auth_code && <Typography variant="caption" color="text.secondary">auth code {net.auth_code}</Typography>}
        <Typography variant="caption" color="text.secondary">STAN {net.stan} · RRN {net.rrn}</Typography>
        {net.three_ds && <Typography variant="caption" color="text.secondary">3-D Secure proof sent · ECI {net.three_ds.eci}</Typography>}
        {net.network_token && <Typography variant="caption" color="text.secondary">Network token •••• {net.network_token.token_last4} with a one-time cryptogram</Typography>}
        {net.stand_in && <Typography variant="caption" color="text.secondary">Stand-in: the bank was down, so the switch approved it for the bank and told the bank later</Typography>}
        {net.stored && <Typography variant="caption" color="text.secondary">Held while the bank was down, then delivered to it in order</Typography>}
      </Stack>
      <Box component="ol" aria-label={`${titleCase(o.type)} network path`}
        sx={{ listStyle: "none", m: 0, p: 0, display: "flex", flexWrap: "wrap", gap: 0.75, alignItems: "center" }}>
        {net.trace.map((h, i) => (
          <Box component="li" key={h.node} sx={{ display: "flex", alignItems: "center", gap: 0.75 }}>
            {i > 0 && <Box component="span" aria-hidden sx={{ color: "text.secondary" }}>→</Box>}
            <Box sx={{ border: "1px solid #C9D1DC", borderRadius: 1, px: 1, py: 0.5, minWidth: 0 }}>
              <Typography variant="body2" fontWeight={600}>{NODE_LABEL[h.node]}</Typography>
              <Typography variant="caption" color="text.secondary" display="block">
                {h.mti_in} → {h.mti_out} · {h.response_code} · {h.elapsed_ms} ms
                {h.stand_in ? " · stood in for the bank" : ""}{h.stored ? " · held for later" : ""}
              </Typography>
            </Box>
          </Box>
        ))}
      </Box>
    </Box>
  );
}

// v2 agentic payments (docs/v2/AGENTIC.md): the shopper's AI agent paid, under a mandate.
function Agent({ p }: { p: Detail }) {
  if (!p.agent) return null;
  return (
    <Section title="Paid by an AI agent">
      <Typography variant="body2">
        The customer's agent <b>{p.agent.name}</b> paid with their saved card, under a mandate they approved with their
        passkey: up to {money(p.agent.per_payment_limit)} a payment and {money(p.agent.total_limit)} in total.
      </Typography>
      <Typography variant="caption" color="text.secondary" display="block" mt={0.5}>
        Mandate {p.agent.mandate}. The agent signed this payment with its own key.
      </Typography>
    </Section>
  );
}

// v2 routing (docs/v2/ROUTING.md): the payment went to the Stripe sandbox instead.
const ROUTE_TEXT: Record<string, string> = {
  policy: "the routing policy sends every card it can take there",
  failover_acquirer_down: "the SecurePay Acquirer was down, so the gateway failed over",
  failover_switch_down: "the SecurePay Switch was down, so the gateway failed over",
};

function Acquirer({ p }: { p: Detail }) {
  if (p.acquirer?.name !== "stripe") return null;
  const auth = p.operations.find((o) => o.type === "authorise");
  return (
    <Section title="Acquirer">
      <Typography variant="body2">
        Sent to <b>Stripe</b>, not the SecurePay Network: {ROUTE_TEXT[p.acquirer.reason ?? ""] ?? "routed by the gateway"}.
        Capture, cancel and refunds go to Stripe too.
      </Typography>
      {auth?.simulator_reference && (
        <Typography variant="caption" color="text.secondary" display="block" mt={0.5}>
          Stripe PaymentIntent {auth.simulator_reference} (Stripe never saw the card number)
        </Typography>
      )}
    </Section>
  );
}

function Network({ p }: { p: Detail }) {
  const traced = p.operations.filter((o) => o.network);
  if (!traced.length) return null;
  return (
    <Section title="Card network">
      <Typography variant="body2" color="text.secondary" mb={0.5}>
        Each call crossed the SecurePay Network: the acquirer sends an ISO 8583 message, the switch routes it, and the
        bank answers with a response code.
      </Typography>
      <Box component="ul" sx={{ listStyle: "none", m: 0, p: 0 }}>
        {traced.map((o) => <NetworkPath key={o.id} o={o} currency={p.currency} />)}
      </Box>
    </Section>
  );
}

// v2 3-D Secure: screening said Verify and the card's bank challenged the shopper.
const THREE_DS_TEXT: Record<ThreeDSecure["status"], string> = {
  pending: "Waiting for the shopper's code",
  authenticated: "Passed: the shopper entered the bank's code",
  failed: "Failed: three wrong codes",
  expired: "Expired before the shopper answered",
};

function ThreeDS({ t }: { t: ThreeDSecure }) {
  return (
    <Section title="3-D Secure">
      <Typography variant="body2" color="text.secondary" mb={1}>
        Screening asked for a check, so {t.bank} challenged the shopper with a code sent to their phone.
      </Typography>
      <Row label="Result" value={<Badge label={THREE_DS_TEXT[t.status]} tone={t.status === "authenticated" ? "dark" : "neutral"} />} />
      {t.eci && <Row label="ECI" value={`${t.eci} (fully authenticated)`} />}
      {t.wrong_codes > 0 && <Row label="Wrong codes" value={String(t.wrong_codes)} />}
    </Section>
  );
}

function Operations({ p }: { p: Detail }) {
  const client = useQueryClient();
  const isAdmin = useStaff().role === "administrator";
  const recheck = useMutation({
    mutationFn: (id: string) => post<{ settled: boolean }>(`/operations/${id}/recheck`),
    onSuccess: () => client.invalidateQueries({ queryKey: ["payment", p.id] }),
  });
  // Shown once anything beyond a plain answered authorisation happened (S4 evidence stays).
  const interesting = p.operations.filter((o) => o.type !== "authorise" || o.status !== "succeeded"
    || o.reconciliation_checks > 0 || o.escalated_at);
  if (!interesting.length && !p.actions.recheck && !p.operations.some((o) => o.notes?.length)) return null;
  return (
    <Section title="Processor operations">
      <Typography variant="body2" color="text.secondary" mb={1}>
        Every call to the card network has its own operation ID. An unanswered call is checked again with the same ID;
        nobody can set its outcome by hand.
      </Typography>
      <ScrollBox label="Processor operations table">
        <Table size="small">
          <TableHead>
            <TableRow><TableCell>Operation</TableCell><TableCell>Type</TableCell><TableCell>Status</TableCell><TableCell>Checks</TableCell><TableCell><SrOnly>Actions</SrOnly></TableCell></TableRow>
          </TableHead>
          <TableBody>
            {p.operations.map((o) => (
              <TableRow key={o.id}>
                <TableCell sx={{ fontFamily: "monospace", fontSize: 12 }}>{o.id}</TableCell>
                <TableCell>{titleCase(o.type)} · {money(o.amount, p.currency)}</TableCell>
                <TableCell>
                  <Badge label={o.escalated_at && o.status === "unresolved" ? "Escalated" : titleCase(o.status)} />
                </TableCell>
                <TableCell>
                  {o.reconciliation_checks}
                  {o.last_checked_at && <Typography variant="caption" color="text.secondary" display="block">last {timeOnly(o.last_checked_at)}</Typography>}
                  {o.next_check_at && <Typography variant="caption" color="text.secondary" display="block">next {timeOnly(o.next_check_at)}</Typography>}
                </TableCell>
                <TableCell align="right">
                  {p.actions.recheck && o.status === "unresolved" && (
                    <Button size="small" variant="outlined" disabled={recheck.isPending} onClick={() => recheck.mutate(o.id)}>
                      Re-check with the card network
                    </Button>
                  )}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </ScrollBox>
      {recheck.data && (
        <Alert severity={recheck.data.settled ? "success" : "warning"} sx={{ mt: 1 }}>
          {recheck.data.settled ? "The card network answered; the operation is settled." : "Still no answer from the card network."}
          {isAdmin && " Record a note on your review below."}
        </Alert>
      )}
      <ErrorAlert error={recheck.error} />
      {p.operations.filter((o) => o.notes?.length || (isAdmin && (o.escalated_at || o.status === "unresolved"))).map((o) => (
        <Box key={o.id} mt={2}>
          {/* UC-42: the administrator records a note on the review; notes never set the outcome. */}
          <Typography variant="subtitle2" component="h3" mb={0.5}>Review notes · {titleCase(o.type)} {o.id}</Typography>
          <NoteList notes={o.notes} empty="No notes yet." />
          {isAdmin && (
            <AddNote path={`/operations/${o.id}/notes`} label="Note on this review" button="Add note"
              onSaved={() => client.invalidateQueries({ queryKey: ["payment", p.id] })} />
          )}
        </Box>
      ))}
    </Section>
  );
}

function refundKey(): string {
  try {
    return `dash-refund-${crypto.randomUUID()}`;
  } catch {
    return `dash-refund-${Date.now()}-${Math.random().toString(36).slice(2)}`;
  }
}

/** Where the money goes back to, in words. */
export function refundDestination(p: Pick<Detail, "card" | "payment_method">): string {
  if (p.card) return cardLabel(p.card);
  return p.payment_method === "paynow" ? "the shopper's PayNow account" : "the shopper";
}

function RefundDialog({ p, open, onClose, simple }: { p: Detail; open: boolean; onClose: () => void; simple: boolean }) {
  const client = useQueryClient();
  const [mode, setMode] = useState<"full" | "partial">("full");
  const [amount, setAmount] = useState("");
  const [reason, setReason] = useState("");
  // Made once each time the dialog opens: a double click sends the same key, so the gateway
  // refunds once. The dialog is remounted for each opening (its key on the page).
  const [key] = useState(refundKey);
  const amountField = useRef<HTMLInputElement>(null);
  const cents = mode === "full" ? p.refundable_amount : parseMoney(amount, p.currency) ?? 0;
  const valid = cents > 0 && cents <= p.refundable_amount;
  const refund = useMutation({
    mutationFn: () => api<Refund>(`/payments/${p.id}/refunds`, {
      method: "POST", headers: { "Idempotency-Key": key },
      body: JSON.stringify({ amount: cents, ...(reason.trim() ? { reason: reason.trim() } : {}) }),
    }),
    onSuccess: () => client.invalidateQueries({ queryKey: ["payment", p.id] }),
  });
  // Choosing a partial refund puts the cursor in the amount (the dialog opens on a full refund).
  useEffect(() => {
    if (mode === "partial") amountField.current?.focus();
  }, [mode]);
  const done = refund.data;
  return (
    <Dialog open={open} onClose={onClose} fullWidth maxWidth="xs" aria-labelledby="refund-title">
      <DialogTitle id="refund-title" fontWeight={700}>Refund payment</DialogTitle>
      <DialogContent>
        {done ? (
          <Alert severity={done.status === "completed" ? "success" : done.status === "failed" ? "error" : "warning"}>
            {done.status === "completed" && `Refunded ${money(done.amount, p.currency)} (${done.reference}).`}
            {done.status === "failed" && `The refund failed (${done.failure_reason}). Nothing was refunded.`}
            {done.status === "unresolved" && `No answer from the card network yet. ${money(done.amount, p.currency)} stays reserved until it is confirmed.`}
          </Alert>
        ) : (
          <Stack gap={2}>
            <Paper sx={{ p: 1.5, bgcolor: "#f0f0f0", border: "none" }}>
              <Row label={simple ? "Paid" : "Captured"} value={money(p.captured_amount, p.currency)} />
              <Row label="Already refunded" value={money(p.refunded_amount, p.currency)} />
              {p.refund_reserved_amount > 0 && <Row label="Reserved (in progress)" value={money(p.refund_reserved_amount, p.currency)} />}
              <Row label={simple ? "Can still refund" : "Refundable"} value={<b>{money(p.refundable_amount, p.currency)}</b>} />
            </Paper>
            <ToggleButtonGroup exclusive size="small" value={mode} onChange={(_, v) => v && setMode(v)} aria-label="Refund type">
              <ToggleButton value="full">Full refund</ToggleButton>
              <ToggleButton value="partial">Partial refund</ToggleButton>
            </ToggleButtonGroup>
            <TextField label="Amount (SGD)" value={mode === "full" ? (p.refundable_amount / 100).toFixed(2) : amount}
              onChange={(e) => setAmount(e.target.value)} disabled={mode === "full"} inputProps={{ inputMode: "decimal" }}
              inputRef={amountField} error={mode === "partial" && amount !== "" && !valid} />
            <TextField label={simple ? "Reason (optional, for your records)" : "Reason (shown in audit log)"} value={reason}
              onChange={(e) => setReason(e.target.value)} inputProps={{ maxLength: 200 }} />
            <Typography variant="caption" color="text.secondary">
              Up to {money(p.refundable_amount, p.currency)}. The money goes back to {refundDestination(p)}. This can't be undone.
            </Typography>
            <ErrorAlert error={refund.error} />
          </Stack>
        )}
      </DialogContent>
      <DialogActions sx={{ px: 3, pb: 2.5 }}>
        <Button variant="outlined" onClick={onClose}>{done ? "Close" : "Cancel"}</Button>
        {!done && (
          <Button variant="contained" disabled={!valid || refund.isPending} onClick={() => refund.mutate()}>
            Refund {valid ? money(cents, p.currency) : ""}
          </Button>
        )}
      </DialogActions>
    </Dialog>
  );
}

function ConfirmButton({ label, confirm, onConfirm, busy, variant }: {
  label: string; confirm: string; onConfirm: () => void; busy: boolean; variant: "contained" | "outlined";
}) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button variant={variant} size="large" onClick={() => setOpen(true)} disabled={busy}>{label}</Button>
      <Dialog open={open} onClose={() => setOpen(false)}>
        <DialogTitle>{label}?</DialogTitle>
        <DialogContent><Typography>{confirm}</Typography></DialogContent>
        <DialogActions>
          <Button onClick={() => setOpen(false)}>Back</Button>
          <Button variant="contained" onClick={() => { setOpen(false); onConfirm(); }}>{label}</Button>
        </DialogActions>
      </Dialog>
    </>
  );
}

export default function PaymentDetail({ refund = false }: { refund?: boolean }) {
  const { paymentId = "" } = useParams();
  const navigate = useNavigate();
  const client = useQueryClient();
  const payment = usePayment(paymentId);
  // v2 simple seller view: what a shop owner needs first; the rest in one closed section.
  const simple = isSimpleView(useStaff());
  const settle = useMutation({
    mutationFn: (action: "capture" | "cancel") => post<Detail>(`/payments/${paymentId}/${action}`),
    onSuccess: (data) => client.setQueryData(["payment", paymentId], data),
    onSettled: () => client.invalidateQueries({ queryKey: ["payments"] }),
  });

  if (payment.isPending && !payment.isError) return <Typography color="text.secondary">Loading…</Typography>;
  if (payment.isError && payment.error instanceof ApiError && payment.error.status === 404) {
    return <Typography>This payment does not exist or belongs to another merchant.</Typography>;
  }
  if (!payment.data) {
    // UC-29 / UC-55: the detail never loaded. Show the last known status from the Payments
    // list, if this browser has it, with its time; nothing can be done from here.
    const known = lastKnownRow(client, paymentId);
    return (
      <>
        <ErrorAlert error={payment.error} />
        {known && (
          <Alert severity="warning" sx={{ mb: 2 }}>
            Last known status: <strong>{statusLabel(known.row.status, known.row.amount, known.row.refunded_amount)}</strong>{" "}
            for {money(known.row.amount)} (payment {known.row.reference}), last updated {longDate(known.at)}.
            Capture, cancel and refund are not available until the payment loads.
          </Alert>
        )}
        <Button variant="outlined" onClick={() => payment.refetch()}>Try again</Button>
      </>
    );
  }
  // A refresh failed after the payment loaded: keep showing what we had, say when it was last
  // updated, and accept no capture, cancel or refund from a status that may be out of date.
  const stale = payment.isError;
  const loaded = payment.data;
  const p: Detail = stale
    ? { ...loaded, actions: { ...loaded.actions, capture: false, cancel: false, refund: false, recheck: false } }
    : loaded;
  const label = (simple ? simpleStatusLabel : statusLabel)(p.status, p.captured_amount, p.refunded_amount);
  const paynow = !p.card && p.payment_method === "paynow";

  return (
    <>
      <Breadcrumbs sx={{ mb: 1.5, fontSize: 13 }}>
        <MuiLink component={Link} to="/payments" color="text.secondary" underline="hover">Payments</MuiLink>
        <Typography fontSize={13} color="text.secondary">{p.reference}</Typography>
      </Breadcrumbs>
      <Stack direction={{ xs: "column", md: "row" }} justifyContent="space-between" gap={2} mb={3}>
        <Box>
          <Typography variant="h4" component="h1">
            {money(p.amount, p.currency)}{p.order_reference ? ` · Order ${p.order_reference}` : ""}
          </Typography>
          <Typography color="text.secondary" variant="body2" mt={0.5}>{subtitle(p, simple)}</Typography>
        </Box>
        <Stack direction="row" gap={1.5} alignItems="center" flexWrap="wrap">
          <Badge label={label} tone={p.refunded_amount ? "dark" : statusTone(p.status)} />
          {p.pending_operation && <Badge label={`${titleCase(p.pending_operation.type)} pending`} />}
          {p.actions.capture && (
            <ConfirmButton label={`Capture ${money(p.amount, p.currency)}`} variant="contained" busy={settle.isPending}
              confirm={`Charge the customer ${money(p.amount, p.currency)} now.`} onConfirm={() => settle.mutate("capture")} />
          )}
          {p.actions.cancel && (
            <ConfirmButton label="Cancel authorisation" variant="outlined" busy={settle.isPending}
              confirm="Release the authorisation. Nothing is charged and this can't be undone."
              onConfirm={() => settle.mutate("cancel")} />
          )}
          {p.actions.refund && (
            <Button variant="contained" size="large" onClick={() => navigate(`/payments/${p.id}/refund`)}>Refund</Button>
          )}
        </Stack>
      </Stack>
      {stale && (
        <Alert severity="warning" sx={{ mb: 2 }}
          action={<Button color="inherit" size="small" onClick={() => payment.refetch()}>Try again</Button>}>
          We couldn't load the latest status. This is the last known status, last updated{" "}
          {longDate(new Date(payment.dataUpdatedAt).toISOString())}. Capture, cancel and refund are not available
          until it loads again.
        </Alert>
      )}
      <ErrorAlert error={settle.error} />
      {settle.data && settle.data.pending_operation && (
        <Alert severity="warning" sx={{ mb: 2 }}>
          The card network has not answered yet. The {settle.data.pending_operation.type} is being checked with the same
          operation ID and this page updates by itself.
        </Alert>
      )}
      {p.outcome && <Alert severity="info" sx={{ mb: 2 }}>{p.outcome.message}</Alert>}

      {simple ? (
        <Stack gap={2.5} minWidth={0} maxWidth={820}>
          <Section title="Summary">
            <Row label="Payment reference" value={p.reference} />
            {p.order_reference && <Row label="Order" value={p.order_reference} />}
            {p.card && <Row label="Paid with" value={cardLabel(p.card)} />}
            {paynow && <Row label="Paid with" value="PayNow" />}
            <Row label="Customer" value={p.customer ?? "Guest"} />
            {p.description && <Row label="Description" value={p.description} />}
            <Row label="Paid / refunded" value={`${money(p.captured_amount, p.currency)} / ${money(p.refunded_amount, p.currency)}`} />
            {p.settlement?.fx && (
              <Row label="Paid to you in SGD" value={
                `${money(p.settlement.captured_amount || p.settlement.amount)} at 1 ${p.currency} = S$ ${p.settlement.fx.rate}`
                + ` · FX fee ${p.settlement.fx.fee_percent}%`} />
            )}
          </Section>
          <Timeline p={p} />
          {(p.status === "captured" || p.refunds.length > 0) && <Refunds refunds={p.refunds} refundable={p.refundable_amount} currency={p.currency} />}
          {p.disputes && p.disputes.length > 0 && <Disputed p={p} />}
          <Accordion disableGutters TransitionProps={{ unmountOnExit: true }} slotProps={{ heading: { component: "h2" } }}
            sx={{ borderRadius: 2, "&:before": { display: "none" } }}>
            <AccordionSummary aria-controls="technical-details" id="technical-details-heading"
              expandIcon={<Box component="span" aria-hidden="true" sx={{ fontSize: 18, lineHeight: 1 }}>▾</Box>}>
              <Typography variant="h6" component="span">Technical details</Typography>
            </AccordionSummary>
            <AccordionDetails>
              <Stack gap={2.5}>
                <Typography variant="body2" color="text.secondary">
                  For a developer or our support team: IDs, fraud screening and the card network.
                </Typography>
                <Section title="IDs">
                  {p.card && <Row label="Card token" value={<Box component="span" sx={{ fontFamily: "monospace", fontSize: 12 }}>{p.card.token}</Box>} />}
                  <Row label="Payment ID" value={<Box component="span" sx={{ fontFamily: "monospace", fontSize: 12 }}>{p.id}</Box>} />
                </Section>
                {p.screening && (
                  <FraudDecision screening={p.screening} badge={riskLabel({ decision: p.screening.outcome, verification: p.verification })} />
                )}
                {p.three_d_secure && <ThreeDS t={p.three_d_secure} />}
                <Acquirer p={p} />
                <Agent p={p} />
                <Operations p={p} />
                <Network p={p} />
                <Webhooks p={p} />
                <FullTimeline p={p} />
              </Stack>
            </AccordionDetails>
          </Accordion>
        </Stack>
      ) : (
        <Box sx={{ display: "grid", gap: 2.5, gridTemplateColumns: { xs: "minmax(0, 1fr)", lg: "minmax(0, 1.6fr) minmax(0, 1fr)" }, alignItems: "start" }}>
          <Stack gap={2.5} minWidth={0}>
            <Section title="Summary">
              <Row label="Payment reference" value={p.reference} />
              <Row label="Merchant" value={p.merchant.name} />
              {p.card && <Row label="Card" value={cardLabel(p.card)} />}
              {paynow && <Row label="Paid with" value="PayNow" />}
              {p.card?.network_token_last4 && <Row label="Paid with" value={`Saved card · network token •••• ${p.card.network_token_last4}`} />}
              {p.card && <Row label="Card token" value={<Box component="span" sx={{ fontFamily: "monospace", fontSize: 12 }}>{p.card.token}</Box>} />}
              <Row label="Customer" value={p.customer ? `${p.customer} (guest)` : "guest"} />
              {p.description && <Row label="Description" value={p.description} />}
              <Row label="Payment ID" value={<Box component="span" sx={{ fontFamily: "monospace", fontSize: 12 }}>{p.id}</Box>} />
              <Row label="Captured / refunded" value={`${money(p.captured_amount, p.currency)} / ${money(p.refunded_amount, p.currency)}`} />
              {p.settlement?.fx && (
                <Row label="Paid to you in SGD" value={
                  `${money(p.settlement.captured_amount || p.settlement.amount)} at 1 ${p.currency} = S$ ${p.settlement.fx.rate}`
                  + ` · FX fee ${p.settlement.fx.fee_percent}%`} />
              )}
            </Section>
            <Timeline p={p} />
            {(p.status === "captured" || p.refunds.length > 0) && <Refunds refunds={p.refunds} refundable={p.refundable_amount} currency={p.currency} />}
            <Operations p={p} />
            <Network p={p} />
            {p.disputes && p.disputes.length > 0 && <Disputed p={p} />}
            <Webhooks p={p} />
            <FullTimeline p={p} />
          </Stack>
          <Stack gap={2} minWidth={0}>
            {p.screening ? (
              <FraudDecision screening={p.screening} badge={riskLabel({ decision: p.screening.outcome, verification: p.verification })} />
            ) : (
              <Section title="Fraud decision">
                <Typography variant="body2" color="text.secondary">Not screened yet: the customer has not paid.</Typography>
              </Section>
            )}
            {p.three_d_secure && <ThreeDS t={p.three_d_secure} />}
            <Acquirer p={p} />
            <Agent p={p} />
            {p.actions.review && p.screening && (
              <Button variant="outlined" size="large" component={Link} to={`/reviews/${p.screening.id}`}>Open in fraud review</Button>
            )}
          </Stack>
        </Box>
      )}
      {(p.actions.refund || refund) && !stale ? (
        <RefundDialog key={String(refund)} p={p} open={refund} simple={simple} onClose={() => navigate(`/payments/${p.id}`)} />
      ) : null}
    </>
  );
}
