// v2 small-merchant revision (docs/v2/SIGN-UP.md): go-live and move-up-to-business requests
// for administrators, at the top of the Merchants page. A business is checked by its UEN and
// payout account; a personal seller by the name on its NRIC (from Singpass Myinfo, simulated)
// matching the name on its payout account. Rejecting needs a reason, which the seller sees.
import { Box, Button, Dialog, DialogActions, DialogContent, DialogTitle, Stack, TextField, Typography } from "@mui/material";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api, post, type Merchant } from "../api/client";
import { shortDate } from "../format";
import { Badge, ErrorAlert, Row, Section } from "./ui";

export function LiveRequests() {
  const client = useQueryClient();
  const list = useQuery({ queryKey: ["merchants"], queryFn: () => api<{ data: Merchant[] }>("/merchants") });
  const [rejecting, setRejecting] = useState<Merchant | null>(null);
  const [reason, setReason] = useState("");
  const refresh = () => client.invalidateQueries({ queryKey: ["merchants"] });
  const approve = useMutation({ mutationFn: (id: string) => post(`/merchants/${id}/live/approve`), onSuccess: refresh });
  const reject = useMutation({
    mutationFn: ({ id, reason }: { id: string; reason: string }) => post(`/merchants/${id}/live/reject`, { reason }),
    onSuccess: () => { setRejecting(null); setReason(""); refresh(); },
  });
  const waiting = (list.data?.data ?? []).filter((m) => m.pending_request);
  if (!waiting.length) return null;
  return (
    <Box mb={2.5}>
      <Section title={`Waiting to go live (${waiting.length})`}>
        <ErrorAlert error={approve.error} />
        <Stack gap={2} divider={<Box sx={{ borderTop: "1px solid #E1E6ED" }} />}>
          {waiting.map((m) => {
            const r = m.pending_request!;
            const personal = r.seller_type === "personal";
            return (
              <Stack key={m.id} direction={{ xs: "column", md: "row" }} gap={2} alignItems={{ md: "flex-start" }}>
                <Box flex={1}>
                  <Stack direction="row" gap={1} alignItems="center" mb={1}>
                    <Typography fontWeight={600}>{m.name}</Typography>
                    <Badge label={r.kind === "upgrade" ? "Move up to business" : personal ? "Personal seller" : "Business"} />
                    <Typography variant="caption" color="text.secondary">sent {shortDate(r.created_at)}</Typography>
                  </Stack>
                  {r.kind === "upgrade" && <Row label="Business name" value={r.business_name} />}
                  {personal && r.kind === "go_live" && (
                    <Row label="Name on NRIC (Myinfo)" value={`${m.identity?.name ?? "not confirmed"} · ${m.identity?.nric ?? ""}`} />
                  )}
                  {r.registration_number && <Row label="UEN" value={r.registration_number} />}
                  <Row label="Payout account" value={`${r.bank} · ${r.account_name} · ending ${r.account_last4}`} />
                  {r.website && <Row label="Website" value={r.website} />}
                </Box>
                <Stack direction="row" gap={1}>
                  <Button variant="contained" disabled={approve.isPending} onClick={() => approve.mutate(m.id)}>Approve</Button>
                  <Button variant="outlined" onClick={() => setRejecting(m)}>Reject</Button>
                </Stack>
              </Stack>
            );
          })}
        </Stack>
      </Section>
      <Dialog open={!!rejecting} onClose={() => setRejecting(null)} fullWidth maxWidth="sm">
        <DialogTitle>Reject {rejecting?.name}'s request</DialogTitle>
        <DialogContent>
          <Typography variant="body2" mb={2}>The seller sees this reason and can send corrected details.</Typography>
          <TextField label="Reason" value={reason} onChange={(e) => setReason(e.target.value)} fullWidth multiline minRows={2} required />
          <ErrorAlert error={reject.error} />
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setRejecting(null)}>Cancel</Button>
          <Button variant="contained" disabled={!reason.trim() || reject.isPending}
            onClick={() => rejecting && reject.mutate({ id: rejecting.id, reason })}>Reject</Button>
        </DialogActions>
      </Dialog>
    </Box>
  );
}
