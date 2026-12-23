// Balance (v2 ledger). No wireframe yet: it reuses the Overview tiles and the D3 list.
// Merchant operators see what they are owed (available and held in reserve), when the next
// reserve is released, every ledger entry behind it and their payouts, and can pay out the
// available balance. Administrators see the gateway's books: money in from the network, our
// fee revenue and every merchant's balances, with the ledger self-check, read-only.
import {
  Alert, Box, Button, Chip, Dialog, DialogActions, DialogContent, DialogTitle, Paper, Stack, Table, TableBody,
  TableCell, TableHead, TableRow, TextField, Typography,
} from "@mui/material";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";
import {
  api, query, type Balance, type GatewayBalance, type LedgerEntry, type LedgerEntryList, type LedgerRules,
  type MerchantBalance, type OwnMerchant, type Page, type Payout, type SettlementFile, type Statement,
} from "../api/client";
import { useStaff } from "../auth";
import { useMode } from "../mode";
import { isSimpleView } from "../simple";
import { helpUrl } from "../site";
import { Pagination } from "../components/Pagination";
import { PAYOUT_BANK, PayoutAccountSection, PersonalLimits } from "../components/PayoutAccount";
import { ErrorAlert, Loading, PageHeader, ScrollBox, Section, Tile } from "../components/ui";
import { longDate, money, parseMoney, shortDate } from "../format";

export const KIND_LABEL: Record<string, string> = {
  capture: "Capture",
  refund: "Refund",
  reserve_release: "Reserve released",
  payout: "Payout",
  dispute: "Chargeback",
  dispute_won: "Chargeback won",
};

export const ACCOUNT_LABEL: Record<string, string> = {
  network_clearing: "Network clearing",
  fee_revenue: "SecurePay fees",
  merchant_available: "Merchant available",
  merchant_reserve: "Merchant reserve",
};

/** v2 simple seller view: the same kinds in a shop owner's words. */
export const SIMPLE_KIND_LABEL: Record<string, string> = { ...KIND_LABEL, capture: "Payment received" };

/** "2.9% + S$ 0.30 per capture, 10% held for 7 days"; "per payment" in the simple view. */
export function rulesText(r: LedgerRules, simple = false): string {
  const pct = (bps: number) => `${(bps / 100).toLocaleString("en-SG", { maximumFractionDigits: 2 })}%`;
  const each = simple ? "payment" : "capture";
  return `Fee ${pct(r.fee_percent_bps)} + ${money(r.fee_fixed)} per ${each}. `
    + `${pct(r.reserve_bps)} of each ${each} is held in reserve for ${r.reserve_hold_days} days.`;
}

/** "Your available balance goes to your Kopi Bank account by itself every day after 9 am". */
export function autoPayoutText(hour: number | undefined): string {
  const when = hour === undefined ? "every day"
    : `every day after ${hour % 12 || 12} ${hour < 12 ? "am" : "pm"} (Singapore time)`;
  return `Your available balance goes to your ${PAYOUT_BANK} account by itself ${when}. `
    + "Use Pay out if you want it sooner.";
}

/** The merchant's side of an entry: what it did to available and reserve. */
function merchantEffect(e: LedgerEntry): { available: number; reserve: number } {
  let available = 0;
  let reserve = 0;
  for (const l of e.lines) {
    if (l.account === "merchant_available") available -= l.amount; // credit-normal
    if (l.account === "merchant_reserve") reserve -= l.amount;
  }
  return { available, reserve };
}

function signed(cents: number): string {
  if (cents === 0) return "–";
  return cents > 0 ? `+${money(cents)}` : money(cents);
}

function LinesTable({ entry }: { entry: LedgerEntry }) {
  const total = entry.lines.reduce((a, l) => a + l.amount, 0);
  return (
    <Table size="small" aria-label={`Lines of ${entry.id}`}>
      <TableHead>
        <TableRow><TableCell>Account</TableCell><TableCell>Line</TableCell><TableCell align="right">Debit</TableCell><TableCell align="right">Credit</TableCell></TableRow>
      </TableHead>
      <TableBody>
        {entry.lines.map((l, i) => (
          <TableRow key={i}>
            <TableCell>{ACCOUNT_LABEL[l.account] ?? l.account}</TableCell>
            <TableCell>{l.memo}</TableCell>
            <TableCell align="right">{l.amount > 0 ? money(l.amount) : ""}</TableCell>
            <TableCell align="right">{l.amount < 0 ? money(-l.amount) : ""}</TableCell>
          </TableRow>
        ))}
        <TableRow>
          <TableCell colSpan={2} sx={{ fontWeight: 600 }}>Total (debits minus credits)</TableCell>
          <TableCell colSpan={2} align="right" sx={{ fontWeight: 600 }}>{total === 0 ? "S$ 0.00, balanced" : money(total)}</TableCell>
        </TableRow>
      </TableBody>
    </Table>
  );
}

function EntryDialog({ entry, labels, onClose }: { entry: LedgerEntry | null; labels: Record<string, string>; onClose: () => void }) {
  return (
    <Dialog open={!!entry} onClose={onClose} fullWidth maxWidth="sm" aria-labelledby="entry-title">
      <DialogTitle id="entry-title">{entry ? `${labels[entry.kind] ?? entry.kind}: ${entry.description}` : "Entry"}</DialogTitle>
      <DialogContent>
        {entry && (
          <>
            <Typography variant="body2" color="text.secondary" mb={1}>
              <code>{entry.id}</code> · {longDate(entry.occurred_at)}{entry.backfilled ? " · added for a payment made before the ledger" : ""}
            </Typography>
            {entry.payment_id && (
              <Typography variant="body2" mb={1}>Payment <Link to={`/payments/${entry.payment_id}`}>{entry.payment_reference}</Link></Typography>
            )}
            <Paper variant="outlined"><ScrollBox label="Entry lines table"><LinesTable entry={entry} /></ScrollBox></Paper>
          </>
        )}
      </DialogContent>
      <DialogActions><Button onClick={onClose}>Close</Button></DialogActions>
    </Dialog>
  );
}

function EntriesSection({ admin, simple = false }: { admin: boolean; simple?: boolean }) {
  const labels = simple ? SIMPLE_KIND_LABEL : KIND_LABEL;
  const kinds = [{ key: "", label: "All" }, ...Object.entries(labels).map(([key, label]) => ({ key, label }))];
  const [params, setParams] = useSearchParams();
  const kind = params.get("kind") ?? "";
  const page = Number(params.get("page") ?? "1") || 1;
  const [open, setOpen] = useState<LedgerEntry | null>(null);
  const { mode } = useMode();
  const list = useQuery({
    queryKey: ["ledger-entries", mode, kind, page],
    queryFn: () => api<LedgerEntryList>(`/ledger/entries${query({ mode, kind, page })}`),
    placeholderData: keepPreviousData,
    refetchInterval: 10_000,
  });
  const set = (next: Record<string, string>) => {
    const merged: Record<string, string> = { kind, ...next };
    if (!("page" in next)) merged.page = "1";
    setParams(new URLSearchParams(Object.entries(merged).filter(([k, v]) => v && !(k === "page" && v === "1"))));
  };
  const data = list.data;
  const cols = admin ? 6 : 5;
  return (
    <Section title="Ledger entries">
      <Stack direction="row" gap={1} flexWrap="wrap" role="group" aria-label="Filter by entry kind" mb={2}>
        {kinds.map((k) => (
          <Chip key={k.key || "all"} clickable label={k.label} onClick={() => set({ kind: k.key })} aria-pressed={kind === k.key}
            sx={{ fontWeight: 600, bgcolor: kind === k.key ? "#13243F" : "#E8ECF2", color: kind === k.key ? "#fff" : "#13243F",
              border: "1px solid #8a8a8a" }} />
        ))}
      </Stack>
      <ErrorAlert error={list.error} />
      <ScrollBox label="Ledger entries table">
        <Table aria-label="Ledger entries">
          <TableHead>
            <TableRow>
              <TableCell>When</TableCell><TableCell>Entry</TableCell>
              {admin && <TableCell>Merchant</TableCell>}
              {admin ? <TableCell align="right">Amount</TableCell> : <><TableCell align="right">Available</TableCell><TableCell align="right">Reserve</TableCell></>}
              <TableCell>Lines</TableCell>
            </TableRow>
          </TableHead>
          <TableBody>
            {data?.data.map((e) => {
              const effect = merchantEffect(e);
              const gross = e.lines.filter((l) => l.amount > 0).reduce((a, l) => a + l.amount, 0);
              return (
                <TableRow key={e.id} hover sx={{ cursor: "pointer" }} onClick={() => setOpen(e)}>
                  <TableCell sx={{ whiteSpace: "nowrap" }}>{shortDate(e.occurred_at)}</TableCell>
                  <TableCell>
                    <Typography variant="body2" fontWeight={600}>
                      <Box component="button" type="button" aria-label={`Open ${labels[e.kind] ?? e.kind} ${e.id}`}
                        onClick={(ev: { stopPropagation: () => void }) => { ev.stopPropagation(); setOpen(e); }}
                        sx={{ font: "inherit", color: "inherit", background: "none", border: 0, p: 0, cursor: "pointer", textAlign: "left",
                          "&:hover": { textDecoration: "underline" }, "&:focus-visible": { outline: "2px solid #13243F", outlineOffset: 2 } }}>
                        {labels[e.kind] ?? e.kind}
                      </Box>
                    </Typography>
                    <Typography variant="caption" color="text.secondary">{e.description}</Typography>
                  </TableCell>
                  {admin && <TableCell>{e.merchant_name}</TableCell>}
                  {admin
                    ? <TableCell align="right">{money(gross)}</TableCell>
                    : <><TableCell align="right">{signed(effect.available)}</TableCell><TableCell align="right">{signed(effect.reserve)}</TableCell></>}
                  <TableCell>{e.lines.length} lines, balanced</TableCell>
                </TableRow>
              );
            })}
            {data && data.data.length === 0 && (
              <TableRow><TableCell colSpan={cols}><Typography color="text.secondary" py={2} textAlign="center">No entries yet. Capture a payment to see its first one.</Typography></TableCell></TableRow>
            )}
          </TableBody>
        </Table>
      </ScrollBox>
      <Pagination page={page} data={data} onChange={(next) => set({ page: String(next) })} />
      <EntryDialog entry={open} labels={labels} onClose={() => setOpen(null)} />
    </Section>
  );
}

function payoutKey(): string {
  try {
    return `dash-payout-${crypto.randomUUID()}`;
  } catch {
    return `dash-payout-${Date.now()}-${Math.random().toString(36).slice(2)}`;
  }
}

/** `blocked` says, on the page, why Pay out can't be used yet (no confirmed account). */
function PayoutForm({ balance, blocked }: { balance: MerchantBalance; blocked?: string }) {
  const client = useQueryClient();
  const [text, setText] = useState("");
  const [error, setError] = useState<string | null>(null);
  // One key per payout attempt: a double click, or a retry after a lost answer, reuses it, so
  // the gateway pays once. A new amount gets a new key.
  const [key, setKey] = useState(payoutKey);
  const { mode } = useMode();
  const pay = useMutation({
    mutationFn: (amount: number) => api<Payout>("/payouts", {
      method: "POST", headers: { "Idempotency-Key": key }, body: JSON.stringify({ amount, mode }),
    }),
    onSuccess: () => {
      setText("");
      setKey(payoutKey());
      client.invalidateQueries({ queryKey: ["balance"] });
      client.invalidateQueries({ queryKey: ["payouts"] });
      client.invalidateQueries({ queryKey: ["ledger-entries"] });
    },
  });
  const submit = (ev: FormEvent) => {
    ev.preventDefault();
    const amount = parseMoney(text);
    if (amount === null) { setError("Enter an amount like 25.00."); return; }
    if (amount < balance.rules.payout_minimum) { setError(`The smallest payout is ${money(balance.rules.payout_minimum)}.`); return; }
    if (amount > balance.available) { setError(`Only ${money(Math.max(balance.available, 0))} is available.`); return; }
    setError(null);
    pay.mutate(amount);
  };
  const off = pay.isPending || !!blocked || balance.available < balance.rules.payout_minimum;
  const changeText = (value: string) => {
    setText(value);
    if (pay.isError) { pay.reset(); setKey(payoutKey()); }
  };
  return (
    <>
    {blocked && <Typography id="payout-blocked" variant="body2" color="text.secondary" mb={1.5}>{blocked}</Typography>}
    <Stack component="form" onSubmit={submit} direction={{ xs: "column", sm: "row" }} gap={1} alignItems={{ sm: "flex-start" }} aria-label="Pay out">
      <TextField size="small" label="Amount (S$)" value={text} onChange={(ev) => changeText(ev.target.value)} disabled={!!blocked}
        error={!!error} helperText={error ?? `Up to ${money(Math.max(balance.available, 0))}`} inputProps={{ inputMode: "decimal" }} />
      <Button type="submit" variant="contained" disabled={off}
        aria-describedby={blocked ? "payout-blocked" : undefined}>Pay out</Button>
      <Button variant="outlined" disabled={off}
        onClick={() => changeText((balance.available / 100).toFixed(2))}>Everything</Button>
      <Box role="status" sx={{ flex: 1 }}>
        {pay.isSuccess && <Alert severity="success">Paid out {money(pay.data.amount)} to your Kopi Bank account{pay.data.account_last4 ? ` ending ${pay.data.account_last4}` : ""}.</Alert>}
      </Box>
      <ErrorAlert error={pay.error} />
    </Stack>
    </>
  );
}

function PayoutsSection() {
  const [page, setPage] = useState(1);
  const { mode } = useMode();
  const list = useQuery({
    queryKey: ["payouts", mode, page],
    queryFn: () => api<Page<Payout>>(`/payouts${query({ mode, page })}`),
    placeholderData: keepPreviousData,
  });
  return (
    <Section title="Payouts">
      <ErrorAlert error={list.error} />
      <ScrollBox label="Payouts table">
        <Table size="small" aria-label="Payouts">
          <TableHead><TableRow><TableCell>When</TableCell><TableCell>Payout</TableCell><TableCell>Status</TableCell><TableCell>Bank reference</TableCell><TableCell align="right">Amount</TableCell></TableRow></TableHead>
          <TableBody>
            {list.data?.data.map((p) => (
              <TableRow key={p.id}>
                <TableCell sx={{ whiteSpace: "nowrap" }}>{shortDate(p.created_at)}</TableCell>
                <TableCell sx={{ fontFamily: "monospace", fontSize: 12 }}>
                  {p.id}
                  {p.automatic && <Typography variant="caption" color="text.secondary" display="block" fontFamily="inherit">Automatic</Typography>}
                </TableCell>
                <TableCell>{p.status === "paid" ? "Paid" : "On its way to the bank"}</TableCell>
                <TableCell sx={{ fontFamily: "monospace", fontSize: 12 }}>{p.bank_reference ?? ""}</TableCell>
                <TableCell align="right">{money(p.amount)}</TableCell>
              </TableRow>
            ))}
            {list.data && list.data.data.length === 0 && (
              <TableRow><TableCell colSpan={5}><Typography color="text.secondary" textAlign="center" py={1}>No payouts yet.</Typography></TableCell></TableRow>
            )}
          </TableBody>
        </Table>
      </ScrollBox>
      <Pagination page={page} data={list.data} onChange={setPage} />
    </Section>
  );
}

// v2 settlement files (docs/v2/SETTLEMENT-FILES.md): one CSV per Singapore day, written by
// the worker after the day ends, that ties every movement to the ledger. Operators see their
// own; administrators see every merchant's, with its name.
function SettlementFilesSection({ admin }: { admin: boolean }) {
  const [page, setPage] = useState(1);
  const { mode } = useMode();
  const list = useQuery({
    queryKey: ["settlements", mode, page],
    queryFn: () => api<Page<SettlementFile>>(`/settlements${query({ mode, page })}`),
    placeholderData: keepPreviousData,
  });
  const cols = admin ? 8 : 7;
  return (
    <Section title="Settlement files">
      <Typography variant="body2" color="text.secondary" mb={1}>
        A CSV for each day your balance moved, written after midnight (Singapore time). Every row is one ledger entry,
        and gross + fees + reserve + payouts = net.
      </Typography>
      <ErrorAlert error={list.error} />
      <ScrollBox label="Settlement files table">
        <Table size="small" aria-label="Settlement files">
          <TableHead><TableRow>
            <TableCell>Day</TableCell>{admin && <TableCell>Merchant</TableCell>}<TableCell align="right">Entries</TableCell>
            <TableCell align="right">Gross</TableCell><TableCell align="right">Fees</TableCell><TableCell align="right">Net</TableCell>
            <TableCell align="right">Closing available</TableCell><TableCell>File</TableCell>
          </TableRow></TableHead>
          <TableBody>
            {list.data?.data.map((f) => (
              <TableRow key={f.id}>
                <TableCell sx={{ whiteSpace: "nowrap" }}>{f.date}</TableCell>
                {admin && <TableCell>{f.merchant_name}</TableCell>}
                <TableCell align="right">{f.rows}</TableCell>
                <TableCell align="right">{money(f.summary.gross)}</TableCell>
                <TableCell align="right">{money(f.summary.fees)}</TableCell>
                <TableCell align="right">{money(f.summary.net)}</TableCell>
                <TableCell align="right">{money(f.summary.closing_available)}</TableCell>
                <TableCell>
                  <Button size="small" component="a" href={`${f.csv_url}${query({ mode })}`} download={f.filename}
                    aria-label={`Download the CSV for ${f.date}${admin && f.merchant_name ? `, ${f.merchant_name}` : ""}`}>
                    CSV
                  </Button>
                  {!f.summary.balanced && <Chip size="small" color="error" label="Does not tie" />}
                </TableCell>
              </TableRow>
            ))}
            {list.data && list.data.data.length === 0 && (
              <TableRow><TableCell colSpan={cols}><Typography color="text.secondary" textAlign="center" py={1}>No settlement files yet. The first is written after the first day with money movement ends.</Typography></TableCell></TableRow>
            )}
          </TableBody>
        </Table>
      </ScrollBox>
      <Pagination page={page} data={list.data} onChange={setPage} />
    </Section>
  );
}

// v2 monthly statements: a PDF for each Singapore month the operator's balance existed, with
// every payment, refund, fee, reserve movement and payout, and the opening and closing balance.
// The current month is "to date" until it ends.
function StatementsSection() {
  const { mode } = useMode();
  const list = useQuery({
    queryKey: ["statements", mode],
    queryFn: () => api<{ object: "list"; count: number; data: Statement[] }>(`/statements${query({ mode })}`),
  });
  return (
    <Section title="Monthly statements">
      <Typography variant="body2" color="text.secondary" mb={1}>
        A PDF for each month: payments, refunds, fees, reserve and payouts, with your opening and closing balance.
      </Typography>
      <ErrorAlert error={list.error} />
      <ScrollBox label="Monthly statements table">
        <Table size="small" aria-label="Monthly statements">
          <TableHead><TableRow>
            <TableCell>Month</TableCell><TableCell>Status</TableCell><TableCell>File</TableCell>
          </TableRow></TableHead>
          <TableBody>
            {list.data?.data.map((s) => (
              <TableRow key={s.month}>
                <TableCell sx={{ whiteSpace: "nowrap" }}>{s.label}</TableCell>
                <TableCell>{s.complete ? "Complete" : "To date"}</TableCell>
                <TableCell>
                  <Button size="small" component="a" href={`${s.pdf_url}${query({ mode })}`} download={s.filename}
                    aria-label={`Download the statement for ${s.label}`}>
                    PDF
                  </Button>
                </TableCell>
              </TableRow>
            ))}
            {list.data && list.data.data.length === 0 && (
              <TableRow><TableCell colSpan={3}><Typography color="text.secondary" textAlign="center" py={1}>No statements yet.</Typography></TableCell></TableRow>
            )}
          </TableBody>
        </Table>
      </ScrollBox>
    </Section>
  );
}

// v2 (docs/v2/BANK.md): payouts go to the merchant's own Kopi Bank account, confirmed with the
// bank. The account's statement lives in the Kopi Bank app, where the seller opened it. Until
// it is confirmed, that section comes first and Pay out says why it can't be used.
function MerchantView({ b, simple }: { b: MerchantBalance; simple: boolean }) {
  const own = useQuery({ queryKey: ["own-merchant"], queryFn: () => api<OwnMerchant>("/merchant") });
  const [details, setDetails] = useState(false);
  const m = own.data;
  const a = m?.payout_account;
  const confirmed = !!a && a.verified !== false && a.bank === PAYOUT_BANK;
  const account = m ? <PayoutAccountSection merchant={m} /> : <ErrorAlert error={own.error} />;
  const blocked = m && !confirmed ? `Add and confirm your ${PAYOUT_BANK} account first: payouts can only go there.` : undefined;
  return (
    <>
      {m && !confirmed && <Box mb={2}>{account}</Box>}
      <Stack direction={{ xs: "column", md: "row" }} gap={2} mb={2}>
        <Tile label="Available to pay out" value={money(b.available)} />
        <Tile label={simple ? "Held for refunds and disputes" : "Held in reserve"} value={money(b.reserve)} />
        <Tile label={simple ? "Next money released" : "Next reserve release"}
          value={b.next_release ? `${money(b.next_release.amount)} on ${shortDate(b.next_release.at)}` : "Nothing held"} />
      </Stack>
      <Typography variant="body2" color="text.secondary" mb={2}>{autoPayoutText(b.auto_payout?.hour_sgt)}</Typography>
      {m?.seller_type === "personal" && m.limits && <Box mb={2}><PersonalLimits merchant={m} /></Box>}
      <Box mb={2}>
        <Section title={`Pay out to ${PAYOUT_BANK}`}>
          <PayoutForm balance={b} blocked={blocked} />
        </Section>
      </Box>
      {simple ? (
        <>
          <Box mb={2}><PayoutsSection /></Box>
          <Box mb={2}><StatementsSection /></Box>
          {(confirmed || !m) && <Box mb={2}>{account}</Box>}
          <Button aria-expanded={details} aria-controls="accounting-details" onClick={() => setDetails(!details)} sx={{ mb: 2 }}>
            {details ? "Hide accounting details" : "Show accounting details"}
          </Button>
          <Box id="accounting-details" hidden={!details}>
            {details && (
              <>
                <Box mb={2}><EntriesSection admin={false} simple /></Box>
                <SettlementFilesSection admin={false} />
              </>
            )}
          </Box>
        </>
      ) : (
        <>
          <Box mb={2}><EntriesSection admin={false} /></Box>
          <Box mb={2}><PayoutsSection /></Box>
          <Box mb={2}><StatementsSection /></Box>
          <Box mb={2}><SettlementFilesSection admin={false} /></Box>
          {(confirmed || !m) && account}
        </>
      )}
    </>
  );
}

function GatewayView({ b }: { b: GatewayBalance }) {
  const owed = b.fee_revenue + b.merchants_available + b.merchants_reserve;
  return (
    <>
      <Stack direction={{ xs: "column", md: "row" }} gap={2} mb={2}>
        <Tile label="Network clearing" value={money(b.network_clearing)} />
        <Tile label="SecurePay fees" value={money(b.fee_revenue)} />
        <Tile label="Owed to merchants" value={money(b.merchants_available + b.merchants_reserve)} />
      </Stack>
      <Box mb={2}>
        {b.check.ok
          ? <Alert severity="success">The books balance: every one of the {b.entries} entries sums to zero, and clearing ({money(b.network_clearing)}) equals fees plus what merchants are owed ({money(owed)}).</Alert>
          : (
            <Alert severity="error">
              The ledger check found {b.check.problems.length} problem{b.check.problems.length === 1 ? "" : "s"}:
              <Box component="ul" sx={{ m: 0, pl: 2 }}>{b.check.problems.map((p) => <li key={p}>{p}</li>)}</Box>
            </Alert>
          )}
      </Box>
      <Box mb={2}>
        <Section title="Merchant balances">
          <ScrollBox label="Merchant balances table">
            <Table size="small" aria-label="Merchant balances">
              <TableHead><TableRow><TableCell>Merchant</TableCell><TableCell align="right">Available</TableCell><TableCell align="right">Reserve</TableCell></TableRow></TableHead>
              <TableBody>
                {b.merchants.map((m) => (
                  <TableRow key={m.merchant_id}>
                    <TableCell>{m.merchant_name}</TableCell>
                    <TableCell align="right">{money(m.available)}</TableCell>
                    <TableCell align="right">{money(m.reserve)}</TableCell>
                  </TableRow>
                ))}
                {b.merchants.length === 0 && (
                  <TableRow><TableCell colSpan={3}><Typography color="text.secondary" textAlign="center" py={1}>No captures yet.</Typography></TableCell></TableRow>
                )}
              </TableBody>
            </Table>
          </ScrollBox>
        </Section>
      </Box>
      <Box mb={2}><EntriesSection admin /></Box>
      <SettlementFilesSection admin />
    </>
  );
}

export function BalancePage() {
  const staff = useStaff();
  const admin = staff.role === "administrator";
  const simple = isSimpleView(staff);
  const { mode } = useMode();
  const balance = useQuery({
    queryKey: ["balance", mode],
    queryFn: () => api<Balance>(`/balance${query({ mode })}`),
    refetchInterval: 10_000,
  });
  const b = balance.data;
  return (
    <>
      <PageHeader title={simple ? "Balance and payouts" : "Balance"}
        subtitle={`${mode === "live" ? "Live mode" : "Test mode"}. ${b ? rulesText(b.rules, simple) : admin ? "The gateway's books." : "What you are owed, and every movement behind it."}`}
        help={admin ? undefined : helpUrl("getting-paid")} />
      <ErrorAlert error={balance.error} />
      {balance.isPending && <Loading />}
      {b?.scope === "merchant" && <MerchantView b={b} simple={simple} />}
      {b?.scope === "gateway" && <GatewayView b={b} />}
    </>
  );
}
