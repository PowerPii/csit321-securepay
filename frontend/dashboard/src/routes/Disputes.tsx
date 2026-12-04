// Disputes (v2 chargebacks, docs/v2/CHARGEBACKS.md). When a shopper's bank charges a payment
// back, the amount and the dispute fee leave the merchant's available balance. A merchant
// operator accepts it, or challenges it with evidence before the deadline; the shopper's bank
// then decides. Administrators see every merchant's disputes, read-only.
import {
  Alert, Box, Button, Dialog, DialogActions, DialogContent, DialogContentText, DialogTitle, Link as MuiLink, Stack,
  Tab, Table, TableBody, TableCell, TableHead, TableRow, Tabs, TextField, Typography,
} from "@mui/material";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { api, post, query, type Dispute } from "../api/client";
import { useStaff } from "../auth";
import { useMode } from "../mode";
import { Pagination } from "../components/Pagination";
import { Badge, ErrorAlert, PageHeader, Row, RowAction, ScrollBox, Section } from "../components/ui";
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

function DisputeDialog({ id, operator, onClose }: { id: string | null; operator: boolean; onClose: () => void }) {
  const client = useQueryClient();
  const [challenging, setChallenging] = useState(false);
  const [evidence, setEvidence] = useState("");
  const q = useQuery({ queryKey: ["dispute", id], queryFn: () => api<Dispute>(`/disputes/${id}`), enabled: !!id,
    refetchInterval: 10_000 });
  const done = () => {
    client.invalidateQueries({ queryKey: ["dispute", id] });
    client.invalidateQueries({ queryKey: ["disputes"] });
    setChallenging(false);
  };
  const accept = useMutation({ mutationFn: () => post<Dispute>(`/disputes/${id}/accept`), onSuccess: done });
  const challenge = useMutation({
    mutationFn: () => post<Dispute>(`/disputes/${id}/challenge`, { evidence: evidence.trim() }), onSuccess: done,
  });
  const close = () => { setChallenging(false); setEvidence(""); accept.reset(); challenge.reset(); onClose(); };
  const d = q.data;
  const open = d?.status === "needs_response";
  const short = evidence.trim().length < EVIDENCE_MIN;
  return (
    <Dialog open={!!id} onClose={close} fullWidth maxWidth="sm" aria-labelledby="dispute-title">
      <DialogTitle id="dispute-title">{d ? `Dispute of ${d.payment_reference}` : "Dispute"}</DialogTitle>
      <DialogContent>
        <ErrorAlert error={q.error ?? accept.error ?? challenge.error} />
        {d && (
          <Stack gap={2}>
            <Box>
              <Row label="Status" value={<Badge label={DISPUTE_STATUS[d.status]} tone={open ? "dark" : "neutral"} />} />
              <Row label="Payment" value={<MuiLink component={Link} to={`/payments/${d.payment_id}`}>{d.payment_reference}</MuiLink>} />
              <Row label="Taken back" value={`${money(d.amount)} plus a ${money(d.fee)} dispute fee`} />
              <Row label="Reason" value={DISPUTE_REASON[d.reason]} />
              <Row label="Opened" value={longDate(d.created_at)} />
              {open && <Row label="Answer by" value={longDate(d.respond_by)} />}
              {d.closed_at && <Row label="Closed" value={longDate(d.closed_at)} />}
              {d.evidence && <Row label="Your evidence" value={<Box sx={{ whiteSpace: "pre-wrap" }}>{d.evidence}</Box>} />}
            </Box>
            {d.status === "won" && <Alert severity="success">The shopper's bank sided with you: {money(d.amount)} came back. The fee stays.</Alert>}
            {d.status === "lost" && <Alert severity="info">The shopper keeps the money.</Alert>}
            {d.status === "under_review" && <Alert severity="info">The shopper's bank sent your evidence to the cardholder and is deciding.</Alert>}
            {open && operator && challenging && (
              <TextField label="Your evidence" multiline minRows={4} value={evidence} autoFocus
                onChange={(e) => setEvidence(e.target.value)} inputProps={{ maxLength: 1000 }}
                helperText={`What shows the payment was right: delivery date, tracking number, who signed for it. ${EVIDENCE_MIN} to 1,000 characters.`} />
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
        {open && operator && !challenging && (
          <>
            <Button disabled={accept.isPending} onClick={() => accept.mutate()}>Accept</Button>
            <Button variant="contained" onClick={() => setChallenging(true)}>Challenge</Button>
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
      <PageHeader title="Disputes" subtitle="Payments a shopper's bank charged back" />
      <ErrorAlert error={list.error} />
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
                    <TableCell>{row.status === "needs_response" ? shortDate(row.respond_by) : ""}</TableCell>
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
