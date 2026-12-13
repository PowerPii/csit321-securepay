// Live risk (v2 streaming risk, docs/v2/STREAMING-RISK.md), for fraud analysts and
// administrators. Screening scores each payment on its own; the stream processor watches what
// happens next across many payments (declines, blocks, refunds, chargebacks) and opens a
// signal when a pattern appears. An open "Verification" signal makes screening ask matching
// payments for a code until it expires; an analyst can clear it early.
import { Alert, Box, Button, Stack, Table, TableBody, TableCell, TableHead, TableRow, Typography } from "@mui/material";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, query } from "../api/client";
import { useMode } from "../mode";
import { Badge, ErrorAlert, PageHeader, ScrollBox, Section, SrOnly, Tile } from "../components/ui";

export interface StreamSignal {
  id: string; rule: string; kind: "ip" | "bin" | "merchant"; display: string; merchant_id: string | null;
  livemode: boolean; action: "verify" | "alert"; status: "open" | "cleared" | "expired";
  value: number; threshold: number; detail: string; times_fired: number;
  opened_at: string; last_fired_at: string; expires_at: string; cleared_at: string | null; cleared_by: string | null;
}
export interface StreamRule {
  code: string; kind: string; metric: string; window_minutes: number; threshold: number;
  action: "verify" | "alert"; hold_minutes: number; min_rate: number | null; baseline_multiple: number | null;
}
export interface StreamOverview {
  livemode: boolean; open: number;
  processor: { last_event_id: number; processed: number; updated_at: string | null; behind: number | null; lag_seconds: number };
  rules: StreamRule[]; signals: StreamSignal[];
}

export const RULE_LABEL: Record<string, string> = {
  ip_failed_burst: "Failed-payment burst from one network",
  bin_failed_burst: "Failed-payment burst on one card range",
  merchant_decline_spike: "Shop's payments failing",
  merchant_refund_spike: "Refund spike",
  merchant_dispute_burst: "Chargeback burst",
};
const STATUS_LABEL: Record<StreamSignal["status"], string> = { open: "Open", cleared: "Cleared", expired: "Expired" };
const ZONE = "Asia/Singapore";
const when = (iso: string | null) => (iso ? new Date(iso).toLocaleString("en-SG", { timeZone: ZONE, hour12: false }) : "–");

/** "5 failed in 10 min" / "rate ≥ 50%" / "≥ 3x usual". */
export function ruleText(r: StreamRule): string {
  const window = r.window_minutes >= 60 ? `${r.window_minutes / 60} h` : `${r.window_minutes} min`;
  let text = `${r.threshold} or more ${r.metric} in ${window}`;
  if (r.min_rate !== null) text += `, at least ${Math.round(r.min_rate * 100)}% of attempts`;
  if (r.baseline_multiple !== null) text += `, ${r.baseline_multiple}x the shop's usual rate`;
  return text;
}

export function LiveRiskPage() {
  const { mode } = useMode();
  const client = useQueryClient();
  const q = useQuery({
    queryKey: ["stream", mode],
    queryFn: () => api<StreamOverview>(`/fraud/stream${query({ mode })}`),
    refetchInterval: 5_000,
  });
  const clear = useMutation({
    mutationFn: (id: string) => api<StreamSignal>(`/fraud/stream/signals/${id}/clear`, { method: "POST" }),
    onSuccess: () => client.invalidateQueries({ queryKey: ["stream"] }),
  });
  const d = q.data;
  const open = d?.signals.filter((s) => s.status === "open") ?? [];
  return (
    <>
      <PageHeader title="Live risk"
        subtitle={`${mode === "live" ? "Live mode" : "Test mode"}. Patterns across many payments, spotted as they happen. An open verification signal asks matching payments for a code.`} />
      {q.error && <ErrorAlert error={q.error} />}
      {clear.error && <ErrorAlert error={clear.error} />}
      {d && (
        <Stack gap={2.5}>
          {open.length > 0 && (
            <Alert severity="warning">
              {open.length} open signal{open.length === 1 ? "" : "s"}: {open.map((s) => `${RULE_LABEL[s.rule] ?? s.rule} (${s.display})`).join(" · ")}.
            </Alert>
          )}
          <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: { xs: "1fr 1fr", md: "repeat(3, 1fr)" } }}>
            <Tile label="Open signals" value={d.open} />
            <Tile label="Events read" value={d.processor.processed.toLocaleString("en-SG")} />
            <Tile label="Waiting to be read" value={d.processor.behind ?? "Not started"} />
          </Box>
          <Section title="Signals">
            <ScrollBox label="Signals table">
              <Table size="small" aria-label="Signals">
                <TableHead><TableRow>
                  <TableCell>Pattern</TableCell><TableCell>Who</TableCell><TableCell>What was seen</TableCell>
                  <TableCell>Effect</TableCell><TableCell>Status</TableCell><TableCell>Last seen</TableCell><TableCell>Until</TableCell><TableCell><SrOnly>Action</SrOnly></TableCell>
                </TableRow></TableHead>
                <TableBody>
                  {d.signals.map((s) => (
                    <TableRow key={s.id}>
                      <TableCell>{RULE_LABEL[s.rule] ?? s.rule}</TableCell>
                      <TableCell>{s.display}</TableCell>
                      <TableCell>{s.detail}{s.times_fired > 1 && <Typography variant="caption" display="block">Fired {s.times_fired} times</Typography>}</TableCell>
                      <TableCell>{s.action === "verify" ? "Verification code" : "Alert only"}</TableCell>
                      <TableCell><Badge label={STATUS_LABEL[s.status]} tone={s.status === "open" ? "dark" : "neutral"} /></TableCell>
                      <TableCell sx={{ whiteSpace: "nowrap" }}>{when(s.last_fired_at)}</TableCell>
                      <TableCell sx={{ whiteSpace: "nowrap" }}>{s.status === "cleared" ? when(s.cleared_at) : when(s.expires_at)}</TableCell>
                      <TableCell>
                        {s.status === "open" && (
                          <Button size="small" disabled={clear.isPending} onClick={() => clear.mutate(s.id)}
                            aria-label={`Clear ${RULE_LABEL[s.rule] ?? s.rule}, ${s.display}`}>Clear</Button>
                        )}
                      </TableCell>
                    </TableRow>
                  ))}
                  {d.signals.length === 0 && (
                    <TableRow><TableCell colSpan={8}><Typography color="text.secondary" textAlign="center" py={1}>No signals yet. They appear here within seconds of a pattern starting.</Typography></TableCell></TableRow>
                  )}
                </TableBody>
              </Table>
            </ScrollBox>
          </Section>
          <Section title="What is watched">
            <ScrollBox label="Rules table">
              <Table size="small" aria-label="Stream rules">
                <TableHead><TableRow><TableCell>Pattern</TableCell><TableCell>Fires at</TableCell><TableCell>Effect</TableCell><TableCell>Stays open</TableCell></TableRow></TableHead>
                <TableBody>
                  {d.rules.map((r) => (
                    <TableRow key={r.code}>
                      <TableCell>{RULE_LABEL[r.code] ?? r.code}</TableCell>
                      <TableCell>{ruleText(r)}</TableCell>
                      <TableCell>{r.action === "verify" ? "Verification code" : "Alert only"}</TableCell>
                      <TableCell>{r.hold_minutes >= 60 ? `${r.hold_minutes / 60} h` : `${r.hold_minutes} min`}</TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </ScrollBox>
          </Section>
        </Stack>
      )}
    </>
  );
}
