// Disputes (v2 chargebacks, docs/v2/CHARGEBACKS.md). When a shopper's bank charges a payment
// back, the amount and the dispute fee leave the merchant's available balance. A merchant
// operator accepts it, or challenges it with evidence before the deadline; the shopper's bank
// then decides. Administrators see every merchant's disputes, read-only.
import {
  Alert, Box, Button, Dialog, DialogActions, DialogContent, DialogContentText, DialogTitle, Link as MuiLink, Stack,
  Tab, Table, TableBody, TableCell, TableHead, TableRow, Tabs, TextField, Typography,
} from "@mui/material";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api, post, query, type Dispute } from "../api/client";
import { useStaff } from "../auth";
import { useMode } from "../mode";
import { Pagination } from "../components/Pagination";
import { Badge, ErrorAlert, Loading, PageHeader, Row, RowAction, ScrollBox, Section } from "../components/ui";
import { helpUrl } from "../site";
import { longDate, money, shortDate } from "../format";

interface DisputeList { count: number; page: number; page_size: number; needs_response: number; data: Dispute[] }

export const DISPUTE_STATUS: Record<Dispute["status"], string> = {
  needs_response: "Needs your answer", under_review: "Bank deciding", won: "Won", lost: "Lost",
};
export const DISPUTE_REASON: Record<Dispute["reason"], string> = {
  fraudulent: "Cardholder says they didn't pay",
  product_not_received: "Not received",
  product_unacceptable: "Not as described or faulty",
  other: "Other",
};
const EVIDENCE_MIN = 20;

/** v2 small-merchant revision: each reason in plain words, for a shop owner who has never
 *  met a chargeback: what the shopper told their bank, and what proof helps a challenge. */
export const DISPUTE_EXPLAINED: Record<Dispute["reason"], { meaning: string; proof: string }> = {
  fraudulent: {
    meaning: "The cardholder told their bank they did not make this payment. Their card may have been stolen, "
      + "or they may not recognise your shop's name on their statement.",
    proof: "Proof the cardholder bought it: the delivery address and who received it, your messages with them, "
      + "or earlier orders they paid for.",
  },
  product_not_received: {
    meaning: "The shopper told their bank the order never arrived.",
    proof: "Proof of delivery: the date, the tracking number and who signed for it, or a photo of the handover.",
  },
  product_unacceptable: {
    meaning: "The shopper told their bank the item was faulty or not what you described.",
    proof: "What you promised and what you sent: your listing at the time, photos of the item, and any messages "
      + "where you offered a return or a replacement.",
  },
  other: {
    meaning: "The shopper's bank took the payment back for another reason.",
    proof: "Anything that shows the shopper got what they paid for: the order, the delivery and your messages with them.",
  },
};

/** Disputes in the chosen mode that wait for the merchant's answer (the menu badge and the
 *  Home warning). Under ["disputes"], so answering one refreshes the count. */
export function useDisputesToAnswer(enabled: boolean): number {
  const { mode } = useMode();
  const q = useQuery({
    queryKey: ["disputes", "to-answer", mode],
    queryFn: () => api<DisputeList>(`/disputes${query({ mode, status: "needs_response", page_size: 1 })}`),
    enabled,
    refetchInterval: 30_000,
  });
  return q.data?.needs_response ?? 0;
}

/** How long is left to answer, in words. */
export function timeLeft(iso: string, now = Date.now()): string {
  const ms = new Date(iso).getTime() - now;
  if (ms <= 0) return "the deadline has passed";
  const days = Math.floor(ms / 86_400_000);
  if (days === 0) return "less than a day left";
  return days === 1 ? "1 day left" : `${days} days left`;
}

function DisputeDialog({ id, operator, onClose }: { id: string | null; operator: boolean; onClose: () => void }) {
  const client = useQueryClient();
  const [challenging, setChallenging] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [evidence, setEvidence] = useState("");
  const acceptButton = useRef<HTMLButtonElement>(null);
  const q = useQuery({ queryKey: ["dispute", id], queryFn: () => api<Dispute>(`/disputes/${id}`), enabled: !!id,
    refetchInterval: 10_000 });
  const done = () => {
    client.invalidateQueries({ queryKey: ["dispute", id] });
    client.invalidateQueries({ queryKey: ["disputes"] });
    // The amount and the fee left the balance when the dispute opened; an answer can move it again.
    client.invalidateQueries({ queryKey: ["balance"] });
    client.invalidateQueries({ queryKey: ["ledger-entries"] });
    setChallenging(false);
    setConfirming(false);
  };
  const accept = useMutation({ mutationFn: () => post<Dispute>(`/disputes/${id}/accept`), onSuccess: done });
  const challenge = useMutation({
    mutationFn: () => post<Dispute>(`/disputes/${id}/challenge`, { evidence: evidence.trim() }), onSuccess: done,
  });
  const close = () => {
    setChallenging(false); setConfirming(false); setEvidence(""); accept.reset(); challenge.reset(); onClose();
  };
  // Back from the question puts focus where it was, on Accept.
  const back = () => { setConfirming(false); setTimeout(() => acceptButton.current?.focus(), 0); };
  const d = q.data;
  const open = d?.status === "needs_response";
  const short = evidence.trim().length < EVIDENCE_MIN;
  return (
    <Dialog open={!!id} onClose={close} fullWidth maxWidth="sm" aria-labelledby="dispute-title">
      <DialogTitle id="dispute-title">
        {d && confirming ? "Accept this dispute?" : d ? `Dispute of ${d.payment_reference}` : "Dispute"}
      </DialogTitle>
      <DialogContent>
        <ErrorAlert error={q.error ?? accept.error ?? challenge.error} />
        {d && open && operator && confirming && (
          <DialogContentText>
            Accept and let the shopper keep {money(d.amount)}? You can't challenge it later.
          </DialogContentText>
        )}
        {d && !confirming && (
          <Stack gap={2}>
            <Box>
              <Row label="Status" value={<Badge label={DISPUTE_STATUS[d.status]} tone={open ? "dark" : "neutral"} />} />
              <Row label="Payment" value={<MuiLink component={Link} to={`/payments/${d.payment_id}`}>{d.payment_reference}</MuiLink>} />
              <Row label="Taken back" value={`${money(d.amount)} plus a ${money(d.fee)} dispute fee`} />
              <Row label="Reason" value={DISPUTE_REASON[d.reason]} />
              <Row label="Opened" value={longDate(d.created_at)} />
              {open && <Row label="Answer by" value={`${longDate(d.respond_by)} (${timeLeft(d.respond_by)})`} />}
              {d.closed_at && <Row label="Closed" value={longDate(d.closed_at)} />}
              {d.evidence && <Row label="Your evidence" value={<Box sx={{ whiteSpace: "pre-wrap" }}>{d.evidence}</Box>} />}
            </Box>
            <Box>
              <Typography variant="subtitle2" component="h3">What this means</Typography>
              <Typography variant="body2" color="text.secondary">{DISPUTE_EXPLAINED[d.reason].meaning}</Typography>
            </Box>
            {d.status === "won" && <Alert severity="success">The shopper's bank sided with you: {money(d.amount)} came back. The fee stays.</Alert>}
            {d.status === "lost" && <Alert severity="info">The shopper keeps the money.</Alert>}
            {d.status === "under_review" && <Alert severity="info">The shopper's bank sent your evidence to the cardholder and is deciding.</Alert>}
            {open && operator && challenging && (
              <TextField label="Your evidence" multiline minRows={4} value={evidence} autoFocus
                onChange={(e) => setEvidence(e.target.value)} inputProps={{ maxLength: 1000 }}
                helperText={`${DISPUTE_EXPLAINED[d.reason].proof} ${EVIDENCE_MIN} to 1,000 characters.`} />
            )}
            {open && operator && !challenging && (
              <DialogContentText>
                Accept if the shopper is right: the money stays with them. Challenge if you can show the payment was right;
                if you do nothing, the dispute is accepted on {shortDate(d.respond_by)}.
              </DialogContentText>
            )}
          </Stack>
        )}
      </DialogContent>
      <DialogActions>
        {open && operator && !challenging && !confirming && (
          <>
            <Button ref={acceptButton} disabled={accept.isPending} onClick={() => setConfirming(true)}>Accept</Button>
            <Button variant="contained" onClick={() => setChallenging(true)}>Challenge</Button>
          </>
        )}
        {open && operator && confirming && (
          <>
            <Button onClick={back} autoFocus>Back</Button>
            <Button variant="contained" color="error" disabled={accept.isPending} onClick={() => accept.mutate()}>
              {accept.isPending ? "Accepting…" : "Accept dispute"}
            </Button>
          </>
        )}
        {open && operator && challenging && (
          <>
            <Button onClick={() => setChallenging(false)}>Back</Button>
            <Button variant="contained" disabled={short || challenge.isPending} onClick={() => challenge.mutate()}>
              {challenge.isPending ? "Sending…" : "Send evidence"}
            </Button>
          </>
        )}
        <Button onClick={close}>Close</Button>
      </DialogActions>
    </Dialog>
  );
}

export function DisputesPage() {
  const staff = useStaff();
  const operator = staff.role === "merchant_operator";
  const { mode } = useMode();
  const [page, setPage] = useState(1);
  const [status, setStatus] = useState<"open" | "">("open");
  const [open, setOpen] = useState<string | null>(null);
  const list = useQuery({
    queryKey: ["disputes", mode, status, page],
    queryFn: () => api<DisputeList>(`/disputes${query({ mode, page, status: status || undefined })}`),
    placeholderData: keepPreviousData, refetchInterval: 10_000,
  });
  const d = list.data;
  return (
    <>
      <PageHeader title="Disputes" subtitle="Payments a shopper's bank charged back" help={helpUrl("disputes")} />
      <Typography variant="body2" color="text.secondary" mb={2} maxWidth={720}>
        A dispute means a shopper asked their bank to take a payment back. The bank takes the amount and a dispute
        fee from your balance straight away. If the shopper is right, accept it. If the sale was fine, send your proof
        before the deadline and the bank decides: if it sides with you, the amount comes back, but the fee does not.
        If you do nothing by the deadline, the dispute is accepted for you.
      </Typography>
      <ErrorAlert error={list.error} />
      {list.isPending && <Loading />}
      {operator && d && d.needs_response > 0 && (
        <Alert severity="warning" sx={{ mb: 2 }}>
          {d.needs_response === 1 ? "1 dispute needs" : `${d.needs_response} disputes need`} your answer.
        </Alert>
      )}
      <Section title={`Disputes (${mode} mode)`}>
        <Tabs value={status} onChange={(_, v) => { setStatus(v); setPage(1); }} aria-label="Which disputes" sx={{ mb: 1 }}>
          <Tab value="open" label="Open" />
          <Tab value="" label="All" />
        </Tabs>
        {d && d.data.length === 0 ? (
          <Typography color="text.secondary">
            {status === "open" ? "No open disputes." : "No disputes yet. They appear here when a shopper's bank charges a payment back."}
          </Typography>
        ) : (
          <ScrollBox label="Disputes table, scrolls sideways">
            <Table aria-label="Disputes">
              <TableHead>
                <TableRow>
                  <TableCell>Payment</TableCell>{!operator && <TableCell>Merchant</TableCell>}
                  <TableCell>Reason</TableCell><TableCell align="right">Amount</TableCell>
                  <TableCell>Status</TableCell><TableCell>Answer by</TableCell>
                </TableRow>
              </TableHead>
              <TableBody>
                {d?.data.map((row) => (
                  <TableRow key={row.id} hover>
                    <TableCell>
                      <RowAction onClick={() => setOpen(row.id)} label={`Open dispute of ${row.payment_reference}`}>
                        {row.payment_reference}
                      </RowAction>
                    </TableCell>
                    {!operator && <TableCell>{row.merchant_name}</TableCell>}
                    <TableCell>{DISPUTE_REASON[row.reason]}</TableCell>
                    <TableCell align="right">{money(row.amount)}</TableCell>
                    <TableCell>
                      <Badge label={DISPUTE_STATUS[row.status]} tone={row.status === "needs_response" ? "dark" : "neutral"} />
                    </TableCell>
                    <TableCell>
                      {row.status === "needs_response" && (
                        <>
                          {shortDate(row.respond_by)}
                          <Typography variant="caption" color="text.secondary" display="block">{timeLeft(row.respond_by)}</Typography>
                        </>
                      )}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </ScrollBox>
        )}
        {d && d.count > d.page_size && <Pagination page={page} data={d} onChange={setPage} />}
      </Section>
      <DisputeDialog id={open} operator={operator} onClose={() => setOpen(null)} />
    </>
  );
}
