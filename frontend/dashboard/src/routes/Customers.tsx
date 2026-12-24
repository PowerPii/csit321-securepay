// Customers (v2 seller upgrade, 24 Dec 2026): the shoppers who paid this shop, by email,
// with what they spent, how often they buy and when they last did. Emails stay masked, as on
// every dashboard page (PDPA): enough to recognise a regular, not to contact them. A customer
// opens on their own page with their payments (GET /internal/customers[/cus_...]).
import {
  Box, Button, MenuItem, Paper, Stack, Table, TableBody, TableCell, TableHead, TableRow, TextField, Typography,
} from "@mui/material";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api, query, type CustomerDetail, type CustomerList } from "../api/client";
import { useStaff } from "../auth";
import { useMode } from "../mode";
import { isSimpleView } from "../simple";
import { Pagination } from "../components/Pagination";
import { Badge, ErrorAlert, Loading, PageHeader, RowAction, ScrollBox, Section, Tile } from "../components/ui";
import { money, shortDate, simpleStatusLabel, statusLabel, statusTone } from "../format";
import { paidWith } from "./PaymentsList";

const SORTS = [
  { value: "spent", label: "Most spent" },
  { value: "orders", label: "Most orders" },
  { value: "recent", label: "Bought most recently" },
];

/** "Regular" from 3 paid orders, "Returning" from 2, else "New". */
export function loyalty(orders: number): string {
  return orders >= 3 ? "Regular" : orders === 2 ? "Returning" : "New";
}

function Search({ initial, onSearch }: { initial: string; onSearch: (q: string) => void }) {
  const [q, setQ] = useState(initial);
  const submit = (e: FormEvent) => { e.preventDefault(); onSearch(q.trim()); };
  return (
    <Stack component="form" role="search" onSubmit={submit} direction="row" gap={1} sx={{ flex: 1, minWidth: 260 }}>
      <TextField size="small" fullWidth label="Find a customer by full email" type="email" value={q}
        onChange={(e) => setQ(e.target.value)} />
      <Button type="submit" variant="outlined">Find</Button>
      {initial && <Button onClick={() => { setQ(""); onSearch(""); }}>Clear</Button>}
    </Stack>
  );
}

export function CustomersPage() {
  const navigate = useNavigate();
  const { mode } = useMode();
  const [params, setParams] = useSearchParams();
  const sort = params.get("sort") || "spent";
  const q = params.get("q") || "";
  const page = Number(params.get("page") || 1);
  const set = (key: string, value: string) => {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value); else next.delete(key);
    if (key !== "page") next.delete("page");
    setParams(next);
  };
  const list = useQuery({
    queryKey: ["customers", mode, sort, q, page],
    queryFn: () => api<CustomerList>(`/customers${query({ mode, sort, q, page, page_size: 25 })}`),
    placeholderData: keepPreviousData,
  });
  const d = list.data;
  return (
    <>
      <PageHeader title="Customers"
        subtitle={`${mode === "live" ? "Live mode" : "Test mode"}. Shoppers who paid you at least once, by email. Emails are partly hidden to protect their privacy.`} />
      {d && (
        <Stack direction="row" gap={2} flexWrap="wrap" mb={2.5}>
          <Tile label="Customers" value={d.summary.customers} />
          <Tile label="Came back to buy again" value={d.summary.returning} />
          <Tile label="Share who came back"
            value={d.summary.customers ? `${Math.round((100 * d.summary.returning) / d.summary.customers)}%` : "–"} />
        </Stack>
      )}
      <Stack direction={{ xs: "column", sm: "row" }} gap={2} mb={2} alignItems={{ sm: "center" }}>
        <Search key={q} initial={q} onSearch={(v) => set("q", v)} />
        <TextField select size="small" label="Sort" value={sort} onChange={(e) => set("sort", e.target.value)} sx={{ minWidth: 220 }}>
          {SORTS.map((s) => <MenuItem key={s.value} value={s.value}>{s.label}</MenuItem>)}
        </TextField>
      </Stack>
      <ErrorAlert error={list.error} />
      {list.isPending && <Loading />}
      {d && d.data.length === 0 && (
        <Typography color="text.secondary" variant="body2" mt={2}>
          {q ? "No customer has paid you with that email address." : "No customers yet. They show here after their first payment."}
        </Typography>
      )}
      {d && d.data.length > 0 && (
        <Paper variant="outlined" sx={{ borderRadius: 2 }}>
          <ScrollBox label="Customers table, scrolls sideways">
            <Table size="small" aria-label="Customers">
              <TableHead>
                <TableRow>
                  <TableCell>Customer</TableCell>
                  <TableCell align="right">Orders</TableCell>
                  <TableCell align="right">Spent</TableCell>
                  <TableCell align="right">Average order</TableCell>
                  <TableCell>Last bought</TableCell>
                  <TableCell>Refunds and disputes</TableCell>
                </TableRow>
              </TableHead>
              <TableBody>
                {d.data.map((c) => (
                  <TableRow key={c.id} hover sx={{ cursor: "pointer" }} onClick={() => navigate(`/customers/${c.id}`)}>
                    <TableCell>
                      <Stack direction="row" gap={1} alignItems="center">
                        <RowAction onClick={() => navigate(`/customers/${c.id}`)}>{c.email ?? "Unknown"}</RowAction>
                        <Badge label={loyalty(c.orders)} tone={c.orders >= 3 ? "dark" : "neutral"} />
                      </Stack>
                    </TableCell>
                    <TableCell align="right">{c.orders}</TableCell>
                    <TableCell align="right">{money(c.spent)}</TableCell>
                    <TableCell align="right">{c.average_order === null ? "–" : money(c.average_order)}</TableCell>
                    <TableCell sx={{ whiteSpace: "nowrap" }}>{shortDate(c.last_paid_at)}</TableCell>
                    <TableCell>
                      {c.refunded === 0 && c.disputes === 0 ? "None"
                        : [c.refunded ? `${money(c.refunded)} refunded` : "", c.disputes ? `${c.disputes} dispute${c.disputes === 1 ? "" : "s"}` : ""]
                          .filter(Boolean).join(", ")}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </ScrollBox>
        </Paper>
      )}
      {d && d.count > d.page_size && <Pagination page={page} data={d} onChange={(p) => set("page", String(p))} />}
    </>
  );
}

export function CustomerPage() {
  const staff = useStaff();
  const navigate = useNavigate();
  const { customerId = "" } = useParams();
  const { mode } = useMode();
  const simple = isSimpleView(staff);
  const q = useQuery({
    queryKey: ["customer", customerId, mode],
    queryFn: () => api<CustomerDetail>(`/customers/${encodeURIComponent(customerId)}${query({ mode })}`),
  });
  const c = q.data;
  const label = simple ? simpleStatusLabel : statusLabel;
  return (
    <>
      <Box mb={1}><Button component={Link} to="/customers" size="small" sx={{ px: 0 }}>← All customers</Button></Box>
      <PageHeader title={c?.email ?? "Customer"}
        subtitle={c ? `${loyalty(c.orders)} customer. First bought ${shortDate(c.first_paid_at) || "–"}, last bought ${shortDate(c.last_paid_at) || "–"}.` : undefined} />
      <ErrorAlert error={q.error} />
      {q.isPending && <Loading />}
      {c && (
        <Stack gap={2.5}>
          <Stack direction="row" gap={2} flexWrap="wrap">
            <Tile label="Paid orders" value={c.orders} />
            <Tile label="Spent" value={money(c.spent)} />
            <Tile label="Average order" value={c.average_order === null ? "–" : money(c.average_order)} />
            <Tile label="Refunded" value={money(c.refunded)} />
            <Tile label="Disputes" value={c.disputes} />
          </Stack>
          <Section title="Their payments">
            <Paper variant="outlined" sx={{ borderRadius: 2 }}>
              <ScrollBox label="Their payments table, scrolls sideways">
                <Table size="small" aria-label="Their payments">
                  <TableHead>
                    <TableRow>
                      <TableCell>Reference</TableCell>
                      <TableCell>Order</TableCell>
                      <TableCell>Created</TableCell>
                      <TableCell align="right">Amount</TableCell>
                      <TableCell>Paid with</TableCell>
                      <TableCell>Status</TableCell>
                    </TableRow>
                  </TableHead>
                  <TableBody>
                    {c.payments.map((p) => (
                      <TableRow key={p.id} hover sx={{ cursor: "pointer" }} onClick={() => navigate(`/payments/${p.id}`)}>
                        <TableCell><RowAction onClick={() => navigate(`/payments/${p.id}`)}>{p.reference}</RowAction></TableCell>
                        <TableCell>{p.order_reference}</TableCell>
                        <TableCell sx={{ whiteSpace: "nowrap" }}>{shortDate(p.created_at)}</TableCell>
                        <TableCell align="right">{money(p.amount, p.currency)}</TableCell>
                        <TableCell>{paidWith(p)}</TableCell>
                        <TableCell><Badge label={label(p.status, p.amount, p.refunded_amount)} tone={statusTone(p.status)} /></TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </ScrollBox>
            </Paper>
            {c.payments.length === 50 && (
              <Typography variant="caption" color="text.secondary" display="block" mt={1}>Showing their newest 50 payments.</Typography>
            )}
          </Section>
        </Stack>
      )}
    </>
  );
}
