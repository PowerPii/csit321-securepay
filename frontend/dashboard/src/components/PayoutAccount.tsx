// v2 (docs/v2/BANK.md): payouts go to one Kopi Bank account, which the seller opens in the
// Kopi Bank app and adds here. SecurePay asks Kopi Bank to confirm it before any money goes:
// the account exists, it is personal for a personal seller and business for a business, the
// name matches, and a business account is under the merchant's UEN.
import { Alert, Box, Button, Stack, TextField, Typography } from "@mui/material";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { ApiError, post, type OwnMerchant } from "../api/client";
import { longDate } from "../format";
import { Badge, ErrorAlert, Row, Section } from "./ui";

export const PAYOUT_BANK = "Kopi Bank";

export interface KopiAccountFields { account_name: string; account_number: string }

export function fieldError(error: unknown, field: string): string | undefined {
  return error instanceof ApiError && error.body?.error?.param === field ? error.message : undefined;
}

/** The two things a seller types for a Kopi Bank account. The bank itself is fixed. */
export function KopiAccountInputs({ value, onChange, error, nameHint, business }: {
  value: KopiAccountFields; onChange: (v: KopiAccountFields) => void; error: unknown;
  nameHint?: string; business: boolean;
}) {
  return (
    <>
      <Typography variant="body2" color="text.secondary">
        Payouts go to a {PAYOUT_BANK} {business ? "business" : "personal"} account. Open one in
        the {PAYOUT_BANK} app first{business ? ", under your UEN" : ""}, then copy its details here.
      </Typography>
      <TextField label="Name on the account" value={value.account_name} required
        onChange={(e) => onChange({ ...value, account_name: e.target.value })}
        error={!!fieldError(error, "account_name")}
        helperText={fieldError(error, "account_name") ?? nameHint} />
      <TextField label={`${PAYOUT_BANK} account number`} value={value.account_number} required
        placeholder="123-45678-9" inputProps={{ inputMode: "numeric" }}
        onChange={(e) => onChange({ ...value, account_number: e.target.value })}
        error={!!fieldError(error, "account_number")}
        helperText={fieldError(error, "account_number") ?? `As shown under Receive in the ${PAYOUT_BANK} app.`} />
    </>
  );
}

export const kopiAccountReady = (v: KopiAccountFields) => !!(v.account_name.trim() && v.account_number.trim());

function ChangeForm({ merchant, onDone }: { merchant: OwnMerchant; onDone?: () => void }) {
  const client = useQueryClient();
  const personal = merchant.seller_type === "personal";
  const [value, setValue] = useState<KopiAccountFields>({
    account_name: merchant.payout_account?.account_name ?? (personal ? merchant.identity?.name ?? "" : merchant.name),
    account_number: "",
  });
  const save = useMutation({
    mutationFn: (body: KopiAccountFields) => post<OwnMerchant>("/merchant/payout-account", { bank: PAYOUT_BANK, ...body }),
    onSuccess: (updated) => {
      client.setQueryData(["own-merchant"], updated);
      client.invalidateQueries({ queryKey: ["balance"] });
      onDone?.();
    },
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    save.mutate({ account_name: value.account_name.trim(), account_number: value.account_number.trim() });
  };
  const general = save.error && !fieldError(save.error, "account_name") && !fieldError(save.error, "account_number");
  return (
    <Box component="form" onSubmit={submit} noValidate aria-label="Payout account">
      <Stack gap={2} maxWidth={420}>
        <KopiAccountInputs value={value} onChange={setValue} error={save.error} business={!personal}
          nameHint={personal && merchant.identity?.name ? `Must be your own account, in the name ${merchant.identity.name}` : undefined} />
        <Stack direction="row" gap={1}>
          <Button type="submit" variant="contained" disabled={save.isPending || !kopiAccountReady(value)}>
            {save.isPending ? `Checking with ${PAYOUT_BANK}…` : "Check and save"}
          </Button>
          {onDone && <Button onClick={onDone} disabled={save.isPending}>Cancel</Button>}
        </Stack>
        {general && <ErrorAlert error={save.error} />}
      </Stack>
    </Box>
  );
}

/** Where payouts go, with a way to add or change it. */
export function PayoutAccountSection({ merchant }: { merchant: OwnMerchant }) {
  const [changing, setChanging] = useState(false);
  const a = merchant.payout_account;
  const confirmed = !!a && a.verified !== false && a.bank === PAYOUT_BANK;
  const blocked = !!merchant.pending_request || merchant.live_status === "pending"
    || (merchant.seller_type === "personal" && !merchant.identity?.verified);
  return (
    <Section title="Payouts go to"
      action={a && !changing && !blocked ? <Button size="small" onClick={() => setChanging(true)}>Change</Button> : undefined}>
      {a && (
        <>
          <Row label="Bank" value={a.bank} />
          <Row label="Account" value={`${a.account_name} · ending ${a.account_last4}`} />
          <Row label="Checked with the bank"
            value={confirmed ? <Badge label={a.verified_at ? `Confirmed ${longDate(a.verified_at)}` : "Confirmed"} />
              : <Badge label="Not confirmed" tone="dark" />} />
        </>
      )}
      {!confirmed && (
        <Alert severity="warning" sx={{ my: 1.5 }}>
          {a ? `Payouts now go only to a ${PAYOUT_BANK} account that ${PAYOUT_BANK} has confirmed. Add yours to keep getting paid.`
            : `Add your ${PAYOUT_BANK} account to get paid. Your balance waits here until then.`}
        </Alert>
      )}
      {blocked && (merchant.pending_request || merchant.live_status === "pending") && (
        <Typography variant="body2" color="text.secondary">You can change this once we have finished checking your request.</Typography>
      )}
      {!blocked && (changing || !confirmed) && (
        <Box mt={a ? 2 : 0}>
          <ChangeForm merchant={merchant} onDone={a && confirmed ? () => setChanging(false) : undefined} />
        </Box>
      )}
    </Section>
  );
}
