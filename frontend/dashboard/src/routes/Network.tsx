// Network health (v2 self-healing, docs/v2/SELF-HEALING.md), for administrators. The worker
// runs an echo test through the card network every few seconds; this page shows each node's
// state from the last one, what the nodes are holding for each other, and every outage as an
// incident that opens, recovers and resolves by itself. Nothing here is a button: the
// network heals without anyone pressing anything.
import { Alert, Box, Paper, Stack, ToggleButton, ToggleButtonGroup, Typography } from "@mui/material";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api/client";
import { DataTable } from "../components/InsightCharts";
import { Badge, ErrorAlert, PageHeader, ScrollBox, Section, Tile } from "../components/ui";

type NodeName = "acquirer" | "switch" | "issuer";
type NodeState = "up" | "down" | "unknown";

export interface NetworkIncident {
  id: string; node: NodeName; status: "open" | "recovering" | "resolved";
  started_at: string; recovered_at: string | null; resolved_at: string | null;
  down_seconds: number; healed_in_seconds: number | null; peak_held: number;
  stand_in_approvals: number; held_follow_ups: number; declined_unavailable: number;
  payments_still_open: number;
}

export interface NetworkOverview {
  checked_at: string | null;
  check_every_seconds: number;
  nodes: Record<NodeName, { status: NodeState; held?: number | null; oldest_held_seconds?: number | null }>;
  stand_in_approvals_last_hour: number;
  incidents: NetworkIncident[];
}

// v2 routing (docs/v2/ROUTING.md): a second acquirer, the Stripe sandbox.
export type RoutingMode = "securepay" | "failover" | "stripe";
export interface RoutingOverview {
  mode: RoutingMode; updated_at: string | null; stripe_configured: boolean;
  network_down: "acquirer" | "switch" | null; routed_to_stripe_last_24h: number;
  by_reason: Record<string, number>;
}
const MODES: { key: RoutingMode; label: string; help: string }[] = [
  { key: "securepay", label: "SecurePay only", help: "Every payment goes through the SecurePay Network." },
  { key: "failover", label: "Fail over to Stripe", help: "The SecurePay Network; if its acquirer or switch is down, cards the Stripe sandbox can take go there instead. A down bank alone stays with us: the switch stands in for it." },
  { key: "stripe", label: "Stripe first", help: "Every card the Stripe sandbox can take goes there (for demos). 3-D Secure, SecurePay Bank and saved cards always stay with us." },
];

export function Routing() {
  const client = useQueryClient();
  const q = useQuery({ queryKey: ["routing"], queryFn: () => api<RoutingOverview>("/routing"), refetchInterval: 10_000 });
  const change = useMutation({
    mutationFn: (mode: RoutingMode) => api<RoutingOverview>("/routing", { method: "PUT", body: JSON.stringify({ mode }) }),
    onSuccess: (d) => client.setQueryData(["routing"], d),
  });
  const d = q.data;
  return (
    <Section title="Routing">
      {q.error && <ErrorAlert error={q.error} />}
      {change.error && <ErrorAlert error={change.error} />}
      {d && (
        <Stack gap={1.5}>
          {!d.stripe_configured && (
            <Alert severity="info">The Stripe sandbox has no test key on this server, so every payment stays on the SecurePay Network whatever is chosen here.</Alert>
          )}
          {d.stripe_configured && d.network_down && d.mode === "failover" && (
            <Alert severity="warning">The SecurePay {d.network_down === "acquirer" ? "Acquirer" : "Switch"} is down: new payments go to the Stripe sandbox.</Alert>
          )}
          <ToggleButtonGroup exclusive size="small" value={d.mode} aria-label="Routing policy"
            onChange={(_, mode: RoutingMode | null) => { if (mode && mode !== d.mode) change.mutate(mode); }}>
            {MODES.map((m) => <ToggleButton key={m.key} value={m.key} disabled={change.isPending}>{m.label}</ToggleButton>)}
          </ToggleButtonGroup>
          <Typography variant="body2" color="text.secondary">{MODES.find((m) => m.key === d.mode)?.help}</Typography>
          <Typography variant="body2">Sent to the Stripe sandbox in the last 24 hours: <b>{d.routed_to_stripe_last_24h}</b></Typography>
        </Stack>
      )}
    </Section>
  );
}

const NODES: { key: NodeName; name: string; role: string }[] = [
  { key: "acquirer", name: "SecurePay Acquirer", role: "Takes the gateway's payments onto the network" },
  { key: "switch", name: "SecurePay Switch", role: "Routes each message; stands in for a bank that is down" },
  { key: "issuer", name: "SecurePay Bank", role: "The card issuer: approves, holds and posts" },
];
const STATE_LABEL: Record<NodeState, string> = { up: "Up", down: "Down", unknown: "Not reachable to test" };
const STATUS_LABEL: Record<NetworkIncident["status"], string> = {
  open: "Down", recovering: "Back up, catching up", resolved: "Healed",
};
const ZONE = "Asia/Singapore";

export const duration = (s: number | null) => {
  if (s === null) return "–";
  if (s < 60) return `${s} s`;
  const m = Math.floor(s / 60);
  return m < 60 ? `${m} min ${s % 60} s` : `${Math.floor(m / 60)} h ${m % 60} min`;
};
const when = (iso: string | null) => (iso ? new Date(iso).toLocaleString("en-SG", { timeZone: ZONE, hour12: false }) : "–");

/** What the node before this one is holding for it (the bank's is held by the switch). */
function heldFor(d: NetworkOverview, node: NodeName): number | null | undefined {
  if (node === "issuer") return d.nodes.switch.held;
  if (node === "switch") return d.nodes.acquirer.held;
  return undefined;
}

function NodeCard({ d, node }: { d: NetworkOverview; node: (typeof NODES)[number] }) {
  const state = d.nodes[node.key]?.status ?? "unknown";
  const held = heldFor(d, node.key);
  return (
    <Paper variant="outlined" sx={{ p: 2, borderRadius: 2, borderLeft: 6,
      borderLeftColor: state === "up" ? "#2E7D4F" : state === "down" ? "#B3261E" : "#8A94A6" }}>
      <Stack direction="row" justifyContent="space-between" alignItems="center" gap={1}>
        <Typography fontWeight={700}>{node.name}</Typography>
        <Badge label={STATE_LABEL[state]} tone={state === "down" ? "dark" : "neutral"} />
      </Stack>
      <Typography variant="body2" color="text.secondary" mt={0.5}>{node.role}</Typography>
      {typeof held === "number" && held > 0 && (
        <Typography variant="body2" mt={1}>{held} message{held === 1 ? "" : "s"} waiting to be delivered to it</Typography>
      )}
    </Paper>
  );
}

export function NetworkPage() {
  const q = useQuery({
    queryKey: ["network"],
    queryFn: () => api<NetworkOverview>("/network"),
    refetchInterval: 3_000,
  });
  const d = q.data;
  const open = d?.incidents.filter((i) => i.status !== "resolved") ?? [];

  return (
    <>
      <PageHeader title="Network health"
        subtitle="Our card network, tested every few seconds. Outages are handled and healed without anyone stepping in." />
      {q.error && <ErrorAlert error={q.error} />}
      {d && (
        <Stack gap={2.5}>
          {open.length > 0 && (
            <Alert severity={open.some((i) => i.status === "open") ? "warning" : "info"}>
              {open.map((i) => `${NODES.find((n) => n.key === i.node)?.name}: ${STATUS_LABEL[i.status].toLowerCase()} for ${duration(i.down_seconds)}`).join(" · ")}.
              {" "}Payments keep going: the switch approves small card payments for the bank, and captures, cancels and refunds wait and are delivered in order.
            </Alert>
          )}
          <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: { xs: "1fr", md: "repeat(3, 1fr)" } }}>
            {NODES.map((n) => <NodeCard key={n.key} d={d} node={n} />)}
          </Box>
          <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: { xs: "1fr 1fr", md: "repeat(3, 1fr)" } }}>
            <Tile label="Last tested" value={d.checked_at ? new Date(d.checked_at).toLocaleTimeString("en-SG", { timeZone: ZONE, hour12: false }) : "Not yet"} />
            <Tile label="Approved by the switch for the bank (last hour)" value={d.stand_in_approvals_last_hour} />
            <Tile label="Outages healed" value={d.incidents.filter((i) => i.status === "resolved").length} />
          </Box>
          <Routing />
          <Section title="Incidents">
            {d.incidents.length === 0
              ? <Typography color="text.secondary">No outages yet. Run <code>python chaos/run.py</code> on the server to take a node down on purpose.</Typography>
              : <ScrollBox label="Incidents, scrolls sideways"><DataTable label="Network incidents"
                  head={["Node", "Status", "Started", "Down for", "Healed in", "Stand-in approvals", "Held and delivered", "Declined (bank unavailable)", "Most held at once"]}
                  rows={d.incidents.map((i) => [
                    NODES.find((n) => n.key === i.node)?.name ?? i.node, STATUS_LABEL[i.status], when(i.started_at),
                    duration(i.down_seconds), duration(i.healed_in_seconds), i.stand_in_approvals,
                    i.held_follow_ups, i.declined_unavailable, i.node === "acquirer" ? `${i.peak_held} open payments` : i.peak_held,
                  ])} /></ScrollBox>}
          </Section>
        </Stack>
      )}
    </>
  );
}
