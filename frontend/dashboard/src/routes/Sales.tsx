// Sales (v2 seller upgrade, 24 Dec 2026): what a shop owner asks after "did I get paid?".
// How much did I sell, compared with before; what sells; when people buy; how they pay; how
// many come back; how many who opened checkout paid. Money is SGD (GET /internal/sales).
// Every chart has the same numbers as a table for screen-reader users.
import {
  Box, Stack, ToggleButton, ToggleButtonGroup, Typography,
} from "@mui/material";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import { api, query, type Sales } from "../api/client";
import { useStaff } from "../auth";
import { useMode } from "../mode";
import { ErrorAlert, Loading, PageHeader, Section, visuallyHidden } from "../components/ui";
import { money } from "../format";

const RANGES = [
  { value: "7d", label: "7 days" },
  { value: "30d", label: "30 days" },
  { value: "90d", label: "90 days" },
] as const;

const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const METHOD_LABELS: Record<Sales["methods"][number]["method"], string> = {
  card: "Card", saved_card: "Saved card", paynow: "PayNow",
};
const METHOD_COLOURS: Record<Sales["methods"][number]["method"], string> = {
  card: "#13243F", saved_card: "#5B7DB1", paynow: "#7A1F5C",
};

export function pct(value: number | null | undefined, digits = 0): string {
  if (value === null || value === undefined) return "–";
  return `${(value * 100).toFixed(digits)}%`;
}

/** "9 pm", "12 am" */
export function hourLabel(h: number): string {
  const suffix = h < 12 ? "am" : "pm";
  return `${h % 12 === 0 ? 12 : h % 12} ${suffix}`;
}

/** The busiest day and hour, as a sentence; null with no orders. */
export function busiest(hours: number[][]): { day: string; from: string; to: string; orders: number } | null {
  let best = { d: 0, h: 0, n: 0 };
  hours.forEach((row, d) => row.forEach((n, h) => { if (n > best.n) best = { d, h, n }; }));
  if (!best.n) return null;
  return { day: DAYS[best.d], from: hourLabel(best.h), to: hourLabel((best.h + 1) % 24), orders: best.n };
}

/** Plain-language highlights for the top of the page. */
export function highlights(s: Sales): string[] {
  const out: string[] = [];
  const t = s.totals;
  if (!t.orders) return out;
  const change = s.change.revenue;
  if (change !== null && Math.abs(change) >= 0.01) {
    out.push(`Sales are ${change > 0 ? "up" : "down"} ${pct(Math.abs(change))} on the ${s.days} days before.`);
  }
  if (s.top_items[0]) out.push(`${s.top_items[0].name} is your best seller (${money(s.top_items[0].revenue)}).`);
  const busy = busiest(s.hours);
  if (busy) out.push(`Shoppers buy most on ${busy.day}s between ${busy.from} and ${busy.to}.`);
  if (t.repeat_rate !== null && t.customers >= 2) {
    out.push(`${pct(t.repeat_rate)} of your customers have bought from you more than once.`);
  }
  if (s.funnel.conversion !== null && s.funnel.abandoned > 0) {
    out.push(`${s.funnel.abandoned} checkout${s.funnel.abandoned === 1 ? " was" : "s were"} opened but not paid. A payment link shared again can win these back.`);
  }
  return out;
}

function Change({ value }: { value: number | null }) {
  if (value === null) return <Typography variant="caption" color="text.secondary">No earlier period to compare</Typography>;
  const up = value >= 0;
  return (
    <Typography variant="caption" sx={{ color: up ? "#16784A" : "#A12830", fontWeight: 600 }}>
      <span aria-hidden="true">{up ? "▲" : "▼"} </span>
      {up ? "Up" : "Down"} {pct(Math.abs(value))} on the period before
    </Typography>
  );
}

function Stat({ label, value, change }: { label: string; value: string; change?: number | null }) {
  return (
    <Box sx={{ p: 2, borderRadius: 2, flex: 1, minWidth: 170, bgcolor: "#fff", boxShadow: "0 1px 2px rgba(19,36,63,.08)", border: "1px solid #E1E6ED" }}>
      <Typography variant="body2" color="text.secondary">{label}</Typography>
      <Typography variant="h5" component="p" mt={0.5}>{value}</Typography>
      {change !== undefined && <Change value={change} />}
    </Box>
  );
}

function RevenueChart({ daily }: { daily: Sales["daily"] }) {
  const W = 720, H = 220, pad = { l: 56, r: 10, t: 12, b: 26 };
  const max = Math.max(100, ...daily.map((d) => d.revenue));
  const step = (W - pad.l - pad.r) / daily.length;
  const bar = Math.max(2, Math.min(26, step * 0.66));
  const y = (v: number) => pad.t + (H - pad.t - pad.b) * (1 - v / max);
  const label = (iso: string) => new Date(`${iso}T00:00:00`).toLocaleDateString("en-SG", { day: "numeric", month: "short" });
  const every = Math.ceil(daily.length / 8);
  return (
    <Box component="svg" viewBox={`0 0 ${W} ${H}`} role="img" sx={{ width: "100%", height: "auto", display: "block" }}
      aria-label={`Sales per day for the last ${daily.length} days`}>
      {[0, max / 2, max].map((t) => (
        <g key={t}>
          <line x1={pad.l} x2={W - pad.r} y1={y(t)} y2={y(t)} stroke="#E1E6ED" />
          <text x={pad.l - 6} y={y(t) + 4} textAnchor="end" fontSize="11" fill="#4A5568">{money(Math.round(t)).replace(".00", "")}</text>
        </g>
      ))}
      {daily.map((d, i) => {
        const x = pad.l + i * step + (step - bar) / 2;
        return (
          <g key={d.date}>
            <title>{`${label(d.date)}: ${money(d.revenue)} from ${d.orders} order${d.orders === 1 ? "" : "s"}`}</title>
            {d.revenue > 0 && <rect x={x} y={y(d.revenue)} width={bar} height={Math.max(1, y(0) - y(d.revenue))} rx="2" fill="#13243F" />}
            {(daily.length - 1 - i) % every === 0 && (
              <text x={x + bar / 2} y={H - 8} textAnchor="middle" fontSize="11" fill="#4A5568">{label(d.date)}</text>
            )}
          </g>
        );
      })}
    </Box>
  );
}

function HiddenTable({ caption, head, rows }: { caption: string; head: string[]; rows: (string | number)[][] }) {
  return (
    <Box sx={visuallyHidden}>
      <table>
        <caption>{caption}</caption>
        <thead><tr>{head.map((h) => <th key={h} scope="col">{h}</th>)}</tr></thead>
        <tbody>{rows.map((r, i) => <tr key={i}>{r.map((c, j) => (j === 0 ? <th key={j} scope="row">{c}</th> : <td key={j}>{c}</td>))}</tr>)}</tbody>
      </table>
    </Box>
  );
}

function Heatmap({ hours }: { hours: number[][] }) {
  const max = Math.max(1, ...hours.flat());
  const cell = (n: number) => (n === 0 ? "#F1F4F8" : `rgba(19, 36, 63, ${0.15 + 0.85 * (n / max)})`);
  return (
    <>
      <Box aria-hidden="true" sx={{ overflowX: "auto" }}>
        <Box sx={{ display: "grid", gridTemplateColumns: "34px repeat(24, minmax(14px, 1fr))", gap: "3px", minWidth: 420 }}>
          {hours.map((row, d) => (
            <Box key={d} sx={{ display: "contents" }}>
              <Typography variant="caption" color="text.secondary" sx={{ lineHeight: "18px" }}>{DAYS[d].slice(0, 3)}</Typography>
              {row.map((n, h) => (
                <Box key={h} title={`${DAYS[d]} ${hourLabel(h)}: ${n} order${n === 1 ? "" : "s"}`}
                  sx={{ height: 18, borderRadius: "3px", bgcolor: cell(n) }} />
              ))}
            </Box>
          ))}
          <Box />
          {Array.from({ length: 24 }, (_, h) => (
            <Typography key={h} variant="caption" color="text.secondary" sx={{ fontSize: 10, whiteSpace: "nowrap", overflow: "visible" }}>
              {h % 6 === 0 ? hourLabel(h) : ""}
            </Typography>
          ))}
        </Box>
      </Box>
      <HiddenTable caption="Orders by day of the week and hour, Singapore time" head={["Day", ...Array.from({ length: 24 }, (_, h) => hourLabel(h))]}
        rows={hours.map((row, d) => [DAYS[d], ...row])} />
    </>
  );
}

function Methods({ methods }: { methods: Sales["methods"] }) {
  const total = methods.reduce((s, m) => s + m.orders, 0);
  return (
    <>
      <Box sx={{ display: "flex", height: 14, borderRadius: 7, overflow: "hidden", bgcolor: "#E8ECF2", mt: 1 }} aria-hidden="true">
        {total > 0 && methods.map((m) => m.orders > 0 && (
          <Box key={m.method} sx={{ width: `${(100 * m.orders) / total}%`, bgcolor: METHOD_COLOURS[m.method] }} />
        ))}
      </Box>
      <Stack component="ul" sx={{ listStyle: "none", p: 0, m: 0, mt: 1.5 }} gap={0.75}>
        {methods.map((m) => (
          <Stack component="li" key={m.method} direction="row" alignItems="center" gap={1}>
            <Box aria-hidden="true" sx={{ width: 10, height: 10, borderRadius: 0.5, bgcolor: METHOD_COLOURS[m.method] }} />
            <Typography variant="body2" sx={{ flex: 1 }}>{METHOD_LABELS[m.method]}</Typography>
            <Typography variant="body2" color="text.secondary">
              {m.orders} order{m.orders === 1 ? "" : "s"}{total ? ` · ${pct(m.orders / total)}` : ""} · {money(m.revenue)}
            </Typography>
          </Stack>
        ))}
      </Stack>
    </>
  );
}

function TopItems({ items, limited }: { items: Sales["top_items"]; limited: boolean }) {
  if (!items.length) {
    return (
      <Typography variant="body2" color="text.secondary">
        Item names come from payment links and from the line items your website sends. None yet in this period.
      </Typography>
    );
  }
  const max = Math.max(...items.map((i) => i.revenue), 1);
  return (
    <Stack component="ol" sx={{ p: 0, m: 0, listStyle: "none" }} gap={1.25}>
      {items.map((it) => (
        <Box component="li" key={it.name}>
          <Stack direction="row" justifyContent="space-between" gap={2}>
            <Typography variant="body2" fontWeight={600} noWrap title={it.name}>{it.name}</Typography>
            <Typography variant="body2" sx={{ whiteSpace: "nowrap" }}>{money(it.revenue)}</Typography>
          </Stack>
          <Box aria-hidden="true" sx={{ mt: 0.5, height: 6, borderRadius: 3, bgcolor: "#E8ECF2" }}>
            <Box sx={{ width: `${(100 * it.revenue) / max}%`, height: "100%", borderRadius: 3, bgcolor: "#1F9D63" }} />
          </Box>
          <Typography variant="caption" color="text.secondary">{it.quantity} sold in {it.orders} order{it.orders === 1 ? "" : "s"}</Typography>
        </Box>
      ))}
      {limited && <Typography variant="caption" color="text.secondary">Counted from your newest 20,000 orders.</Typography>}
    </Stack>
  );
}

function Funnel({ f }: { f: Sales["funnel"] }) {
  const steps = [
    { label: "Checkouts opened", n: f.started },
    { label: "Card or PayNow entered", n: f.submitted },
    { label: "Paid", n: f.paid },
  ];
  const max = Math.max(1, f.started);
  return (
    <Stack gap={1.25}>
      {steps.map((s) => (
        <Box key={s.label}>
          <Stack direction="row" justifyContent="space-between">
            <Typography variant="body2">{s.label}</Typography>
            <Typography variant="body2" fontWeight={600}>{s.n}</Typography>
          </Stack>
          <Box aria-hidden="true" sx={{ mt: 0.5, height: 10, borderRadius: 5, bgcolor: "#E8ECF2" }}>
            <Box sx={{ width: `${(100 * s.n) / max}%`, height: "100%", borderRadius: 5, bgcolor: "#13243F" }} />
          </Box>
        </Box>
      ))}
      <Typography variant="body2" color="text.secondary">
        {f.conversion === null ? "No checkouts opened in this period."
          : `${pct(f.conversion)} of checkouts were paid. ${f.abandoned} not finished, ${f.declined} failed (declined by the bank or stopped as risky).`}
      </Typography>
    </Stack>
  );
}

export default function SalesPage() {
  const staff = useStaff();
  const { mode } = useMode();
  const [params, setParams] = useSearchParams();
  const range = (RANGES.find((r) => r.value === params.get("range"))?.value ?? "30d");
  const q = useQuery({
    queryKey: ["sales", mode, range],
    queryFn: () => api<Sales>(`/sales${query({ mode, range })}`),
    placeholderData: keepPreviousData,
    refetchInterval: 60_000,
  });
  const s = q.data;
  const scope = staff.merchant?.name ?? "All merchants";
  const notes = s ? highlights(s) : [];
  return (
    <>
      <PageHeader title="Sales"
        subtitle={`${mode === "live" ? "Live mode" : "Test mode"}. ${scope}, Singapore time. Amounts in SGD.`}
        action={
          <ToggleButtonGroup exclusive size="small" value={range} aria-label="Period"
            onChange={(_, v) => { if (v) { const next = new URLSearchParams(params); next.set("range", v); setParams(next, { replace: true }); } }}>
            {RANGES.map((r) => <ToggleButton key={r.value} value={r.value} sx={{ px: 1.75 }}>{r.label}</ToggleButton>)}
          </ToggleButtonGroup>
        } />
      <ErrorAlert error={q.error} />
      {q.isPending && <Loading />}
      {s && (
        <Stack gap={2.5}>
          {notes.length > 0 && (
            <Box component="section" aria-label="Highlights"
              sx={{ p: 2, borderRadius: 2, bgcolor: "#EEF3FA", border: "1px solid #D3DEEE" }}>
              <Typography variant="subtitle2" component="h2" mb={0.5}>At a glance</Typography>
              <Stack component="ul" sx={{ m: 0, pl: 2.5 }} gap={0.25}>
                {notes.map((n) => <Typography component="li" variant="body2" key={n}>{n}</Typography>)}
              </Stack>
            </Box>
          )}
          <Stack direction="row" flexWrap="wrap" gap={2}>
            <Stat label="Sales" value={money(s.totals.revenue)} change={s.change.revenue} />
            <Stat label="Orders" value={String(s.totals.orders)} change={s.change.orders} />
            <Stat label="Average order" value={s.totals.average_order === null ? "–" : money(s.totals.average_order)} change={s.change.average_order} />
            <Stat label="After refunds" value={money(s.totals.net)} change={s.change.net} />
            <Stat label="Customers" value={String(s.totals.customers)} change={s.change.customers} />
          </Stack>
          <Section title={`Sales per day, last ${s.days} days`}>
            {s.totals.orders === 0 ? (
              <Typography variant="body2" color="text.secondary">No paid orders in this period yet. Share a payment link to get your first sale.</Typography>
            ) : (
              <>
                <RevenueChart daily={s.daily} />
                <HiddenTable caption={`Sales per day, last ${s.days} days`} head={["Day", "Orders", "Sales"]}
                  rows={s.daily.map((d) => [d.date, d.orders, money(d.revenue)])} />
                {s.best_day && (
                  <Typography variant="body2" color="text.secondary" mt={1}>
                    Best day: {new Date(`${s.best_day.date}T00:00:00`).toLocaleDateString("en-SG", { weekday: "long", day: "numeric", month: "long" })}, {money(s.best_day.revenue)} from {s.best_day.orders} order{s.best_day.orders === 1 ? "" : "s"}.
                  </Typography>
                )}
              </>
            )}
          </Section>
          <Box sx={{ display: "grid", gridTemplateColumns: { xs: "minmax(0, 1fr)", lg: "1fr 1fr" }, gap: 2.5, alignItems: "start" }}>
            <Section title="Best sellers">
              <TopItems items={s.top_items} limited={s.items_limited} />
            </Section>
            <Section title="How shoppers pay">
              <Methods methods={s.methods} />
            </Section>
            <Section title="Busiest times">
              <Heatmap hours={s.hours} />
              <Typography variant="body2" color="text.secondary" mt={1}>
                Darker squares had more orders. A good time to post your payment link or run an offer.
              </Typography>
            </Section>
            <Section title="Checkout">
              <Funnel f={s.funnel} />
            </Section>
          </Box>
          <Stack direction="row" flexWrap="wrap" gap={2}>
            <Stat label="Returning customers" value={`${s.totals.repeat_customers} (${pct(s.totals.repeat_rate)})`} />
            <Stat label="Refunded" value={`${money(s.totals.refunded)} (${pct(s.totals.refund_rate, 1)})`} />
          </Stack>
        </Stack>
      )}
    </>
  );
}
