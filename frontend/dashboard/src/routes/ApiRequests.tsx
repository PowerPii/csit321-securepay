// Developers → API requests (v2 developer upgrade, 24 Dec 2026). Every call the shop's
// website made to the merchant API in the last 30 days: method, path, HTTP status, time
// taken, error code, Idempotency-Key and the SecurePay-Request-Id to quote to support. The
// gateway never keeps bodies, keys or query strings (apps/apilog). Operators see their own
// shop, administrators every merchant (GET /internal/api-requests).
import {
  Box, Button, Chip, Collapse, IconButton, MenuItem, Paper, Stack, Table, TableBody, TableCell, TableHead, TableRow,
  TextField, Tooltip, Typography,
} from "@mui/material";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Fragment, useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, query, type ApiRequestList, type ApiRequestRow } from "../api/client";
import { useStaff } from "../auth";
import { useMode } from "../mode";
import { Pagination } from "../components/Pagination";
import { ErrorAlert, Loading, PageHeader, Row, ScrollBox, SrOnly, Tile } from "../components/ui";
import { longDate, shortDate } from "../format";

const STATUSES = [
  { value: "", label: "All" },
  { value: "ok", label: "Succeeded" },
  { value: "error", label: "Failed" },
  { value: "4xx", label: "4xx (request problem)" },
  { value: "5xx", label: "5xx (our side)" },
];

/** Where a request's object lives in the dashboard, when its path names one. */
export function objectLink(path: string): string | null {
  const payment = path.match(/^\/v1\/payments\/(pay_[0-9A-Za-z]+)/);
  return payment ? `/payments/${payment[1]}` : null;
}

export function statusTone(status: number): { bg: string; fg: string } {
  if (status >= 500) return { bg: "#FBE3E4", fg: "#8C1D24" };
  if (status >= 400) return { bg: "#FFF1D6", fg: "#6B4A00" };
  return { bg: "#E2F4EA", fg: "#11633C" };
}

function StatusChip({ status }: { status: number }) {
  const t = statusTone(status);
  return <Chip size="small" label={status} sx={{ fontWeight: 700, height: 22, bgcolor: t.bg, color: t.fg, fontFamily: "ui-monospace, monospace" }} />;
}

function Copy({ text, label }: { text: string; label: string }) {
  const [done, setDone] = useState(false);
  return (
    <Tooltip title={done ? "Copied" : `Copy ${label}`}>
      <IconButton size="small" aria-label={`Copy ${label}`}
        onClick={(e) => { e.stopPropagation(); void navigator.clipboard?.writeText(text).then(() => { setDone(true); setTimeout(() => setDone(false), 1500); }); }}>
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
          <rect x="9" y="9" width="12" height="12" rx="2" /><path d="M5 15V5a2 2 0 0 1 2-2h10" />
        </svg>
      </IconButton>
    </Tooltip>
  );
}

const mono = { fontFamily: "ui-monospace, SFMono-Regular, Menlo, monospace", fontSize: 13 };

function Detail({ r }: { r: ApiRequestRow }) {
  const link = objectLink(r.path);
  return (
    <Box sx={{ p: 2, bgcolor: "#F7F9FC", borderRadius: 1.5, maxWidth: 720 }}>
      <Row label="Request ID" value={<Stack direction="row" alignItems="center" justifyContent="flex-end"><Box component="code" sx={mono}>{r.id}</Box><Copy text={r.id} label="request ID" /></Stack>} />
      <Row label="Time" value={longDate(r.created_at)} />
      <Row label="Took" value={`${r.duration_ms} ms`} />
      {r.error_code && <Row label="Error code" value={<Box component="code" sx={mono}>{r.error_code}</Box>} />}
      <Row label="Idempotency-Key" value={r.idempotency_key ? <Box component="code" sx={mono}>{r.idempotency_key}</Box> : "None"} />
      {r.replayed && <Row label="Answer" value="Repeated from the first request with this Idempotency-Key (nothing was done twice)" />}
      <Row label="API key" value={<Box component="code" sx={mono}>{r.key_hint}…</Box>} />
      {r.user_agent && <Row label="Client" value={<Box component="code" sx={mono}>{r.user_agent}</Box>} />}
      {link && <Row label="Object" value={<Button size="small" component={Link} to={link}>Open payment</Button>} />}
    </Box>
  );
}

function SearchBox({ initial, onSearch }: { initial: string; onSearch: (q: string) => void }) {
  const [q, setQ] = useState(initial);
  const submit = (e: FormEvent) => { e.preventDefault(); onSearch(q.trim()); };
  return (
    <Stack component="form" role="search" onSubmit={submit} direction="row" gap={1} sx={{ flex: 1, minWidth: 260 }}>
      <TextField size="small" fullWidth label="Request ID, Idempotency-Key or path" value={q} onChange={(e) => setQ(e.target.value)} />
      <Button type="submit" variant="outlined">Search</Button>
    </Stack>
  );
}

export default function ApiRequestsPage() {
  const staff = useStaff();
  const { mode } = useMode();
  const [params, setParams] = useSearchParams();
  const status = params.get("status") || "";
  const q = params.get("q") || "";
  const page = Number(params.get("page") || 1);
  const [open, setOpen] = useState<string | null>(null);
  const all = staff.merchant === null;
  const set = (key: string, value: string) => {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value); else next.delete(key);
    if (key !== "page") next.delete("page");
    setParams(next);
  };
  const list = useQuery({
    queryKey: ["api-requests", mode, status, q, page],
    queryFn: () => api<ApiRequestList>(`/api-requests${query({ mode, status, q, page, page_size: 50 })}`),
    placeholderData: keepPreviousData,
    refetchInterval: 10_000,
  });
  const d = list.data;
  const s = d?.summary;
  return (
    <>
      <PageHeader title="API requests"
        subtitle={`${mode === "live" ? "Live mode" : "Test mode"}. Every call your website made to the SecurePay API${s ? ` in the last ${s.retention_days} days` : ""}. Bodies and keys are never kept.`} />
      {s && (
        <Stack direction="row" gap={2} flexWrap="wrap" mb={2.5}>
          <Tile label="Requests, last 24 hours" value={s.requests_24h} />
          <Tile label="Failed, last 24 hours" value={`${s.errors_24h}${s.error_rate_24h !== null ? ` (${Math.round(s.error_rate_24h * 100)}%)` : ""}`} />
          <Tile label="Typical time (p50)" value={s.p50_ms === null ? "–" : `${s.p50_ms} ms`} />
          <Tile label="Slowest 5% over (p95)" value={s.p95_ms === null ? "–" : `${s.p95_ms} ms`} />
        </Stack>
      )}
      <Stack direction={{ xs: "column", sm: "row" }} gap={2} mb={2} alignItems={{ sm: "center" }}>
        <SearchBox key={q} initial={q} onSearch={(v) => set("q", v)} />
        <TextField select size="small" label="Result" value={status} onChange={(e) => set("status", e.target.value)} sx={{ minWidth: 200 }}>
          {STATUSES.map((o) => <MenuItem key={o.value} value={o.value}>{o.label}</MenuItem>)}
        </TextField>
      </Stack>
      <ErrorAlert error={list.error} />
      {list.isPending && <Loading />}
      {d && d.data.length === 0 && (
        <Typography color="text.secondary" variant="body2" mt={2}>
          {q || status ? "No requests match." : "No API requests yet. They show here as soon as your website calls the API with its key."}
        </Typography>
      )}
      {d && d.data.length > 0 && (
        <Paper variant="outlined" sx={{ borderRadius: 2 }}>
          <ScrollBox label="API requests table, scrolls sideways">
            <Table size="small" aria-label="API requests">
              <TableHead>
                <TableRow>
                  <TableCell><SrOnly>Details</SrOnly></TableCell>
                  <TableCell>Status</TableCell>
                  <TableCell>Request</TableCell>
                  {all && <TableCell>Merchant</TableCell>}
                  <TableCell align="right">Took</TableCell>
                  <TableCell>Time</TableCell>
                </TableRow>
              </TableHead>
              <TableBody>
                {d.data.map((r) => {
                  const shown = open === r.id;
                  return (
                    <Fragment key={r.id}>
                      <TableRow hover sx={{ cursor: "pointer", "& > td": { borderBottom: shown ? 0 : undefined } }}
                        onClick={() => setOpen(shown ? null : r.id)}>
                        <TableCell padding="checkbox">
                          <IconButton size="small" aria-expanded={shown} aria-label={`${shown ? "Hide" : "Show"} details of ${r.method} ${r.path}`}
                            onClick={(e) => { e.stopPropagation(); setOpen(shown ? null : r.id); }}>
                            <Box component="span" aria-hidden="true" sx={{ display: "inline-block", transform: shown ? "rotate(90deg)" : "none", transition: "transform .15s" }}>›</Box>
                          </IconButton>
                        </TableCell>
                        <TableCell><StatusChip status={r.status} /></TableCell>
                        <TableCell>
                          <Box component="span" sx={{ ...mono, fontWeight: 700, mr: 1 }}>{r.method}</Box>
                          <Box component="span" sx={mono}>{r.path}</Box>
                          {r.error_code && <Typography variant="caption" display="block" color="text.secondary" sx={mono}>{r.error_code}</Typography>}
                          {r.replayed && <Typography variant="caption" display="block" color="text.secondary">Repeated answer (same Idempotency-Key)</Typography>}
                        </TableCell>
                        {all && <TableCell>{r.merchant?.name}</TableCell>}
                        <TableCell align="right" sx={{ whiteSpace: "nowrap" }}>{r.duration_ms} ms</TableCell>
                        <TableCell sx={{ whiteSpace: "nowrap" }}>{shortDate(r.created_at)}</TableCell>
                      </TableRow>
                      <TableRow>
                        <TableCell colSpan={all ? 6 : 5} sx={{ py: 0, borderBottom: shown ? undefined : 0 }}>
                          <Collapse in={shown} unmountOnExit><Box py={1.5}><Detail r={r} /></Box></Collapse>
                        </TableCell>
                      </TableRow>
                    </Fragment>
                  );
                })}
              </TableBody>
            </Table>
          </ScrollBox>
        </Paper>
      )}
      {d && d.count > d.page_size && <Pagination page={page} data={d} onChange={(p) => set("page", String(p))} />}
    </>
  );
}
