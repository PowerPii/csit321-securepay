// v2 simple seller view on a phone: payments as stacked cards instead of a wide table, with
// the reference, amount, status, date and a Refund button where one can still be made.
import { Button, Paper, Stack, Typography } from "@mui/material";
import { useNavigate } from "react-router-dom";
import type { PaymentRow } from "../api/client";
import { money, shortDate, simpleStatusLabel } from "../format";
import { canOfferRefund } from "../simple";
import { Badge, RowAction } from "./ui";

export function PaymentCards({ rows, label }: { rows: PaymentRow[]; label: string }) {
  const navigate = useNavigate();
  return (
    <Stack component="ul" aria-label={label} gap={1.5} sx={{ listStyle: "none", m: 0, p: 0 }}>
      {rows.map((p) => (
        <Paper component="li" key={p.id} variant="outlined" sx={{ p: 1.5, borderRadius: 2 }}>
          <Stack direction="row" justifyContent="space-between" alignItems="baseline" gap={1}>
            <Typography fontWeight={600} sx={{ wordBreak: "break-all" }}>
              <RowAction onClick={() => navigate(`/payments/${p.id}`)}>{p.reference}</RowAction>
            </Typography>
            <Typography fontWeight={700} sx={{ whiteSpace: "nowrap" }}>{money(p.amount, p.currency)}</Typography>
          </Stack>
          <Stack direction="row" justifyContent="space-between" alignItems="center" gap={1} mt={1}>
            <Stack direction="row" alignItems="center" gap={1} flexWrap="wrap">
              <Badge label={simpleStatusLabel(p.status, p.amount, p.refunded_amount)}
                tone={p.status === "captured" ? "dark" : "neutral"} />
              <Typography variant="body2" color="text.secondary">{shortDate(p.created_at)}</Typography>
            </Stack>
            {canOfferRefund(p) && (
              <Button size="small" variant="outlined" aria-label={`Refund ${p.reference}`}
                onClick={() => navigate(`/payments/${p.id}/refund`)}>
                Refund
              </Button>
            )}
          </Stack>
        </Paper>
      ))}
    </Stack>
  );
}
