// v2 small-merchant revision (docs/v2/SIGN-UP.md): going live, for merchant operators.
// A merchant tries everything in test mode first. To take real payments it sends its payout
// bank account (and its UEN, for a business) once, and an administrator checks it. A personal
// seller (no UEN) first confirms who they are with Singpass Myinfo (simulated in this sandbox),
// can only be paid into an account in their own name, has a monthly limit and a longer payout
// wait, and can move up to a business later without losing anything.
import {
  Alert, Box, Button, Checkbox, FormControlLabel, LinearProgress, MenuItem, Stack, TextField, Typography,
} from "@mui/material";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { ApiError, api, post, type OwnMerchant } from "../api/client";
import { Badge, ErrorAlert, PageHeader, Row, Section } from "../components/ui";
import { money } from "../format";

const BANKS = ["DBS / POSB", "OCBC", "UOB", "Maybank", "Standard Chartered", "HSBC", "Citibank", "Trust Bank", "GXS Bank"];

const STATUS: Record<string, { label: string; text: string }> = {
  not_started: { label: "Test mode", text: "You can try everything in test mode. Send the details below when you are ready for real payments." },
  pending: { label: "Being checked", text: "We are checking your details. We will email you once it is done, usually within one working day." },
  approved: { label: "Live", text: "You can take real payments. Switch the dashboard to live mode to see them." },
  rejected: { label: "Needs changes", text: "Your request was not approved. Correct the details below and send them again." },
};

function fieldError(error: unknown, field: string): string | undefined {
  return error instanceof ApiError && error.body?.error?.param === field ? error.message : undefined;
}

function useOwn() {
  return useQuery({ queryKey: ["own-merchant"], queryFn: () => api<OwnMerchant>("/merchant") });
}

function useSave<T>(path: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: T) => post<OwnMerchant>(path, body),
    onSuccess: (merchant) => {
      client.setQueryData(["own-merchant"], merchant);
      client.invalidateQueries({ queryKey: ["me"] });
    },
  });
}

/** Personal sellers: the simulated Singpass Myinfo step, with its notice and consent. */
function Identity() {
  const notice = useQuery({ queryKey: ["identity-notice"],
    queryFn: () => api<{ notice: string; notice_version: string }>("/merchant/identity") });
  const [consent, setConsent] = useState(false);
  const [nric, setNric] = useState("");
  const [name, setName] = useState("");
  const save = useSave<{ consent: boolean; nric: string; name: string }>("/merchant/identity");
  const submit = (e: FormEvent) => {
    e.preventDefault();
    save.mutate({ consent, nric: nric.trim().toUpperCase(), name });
  };
  return (
    <Section title="1. Confirm who you are with Singpass">
      <Typography variant="body2" mb={2}>{notice.data?.notice}</Typography>
      <Box component="form" onSubmit={submit} noValidate>
        <FormControlLabel
          control={<Checkbox checked={consent} onChange={(e) => setConsent(e.target.checked)} />}
          label={<Typography variant="body2">I agree to share my name and NRIC from Myinfo for this</Typography>} />
        {consent && (
          <Stack gap={2} mt={1} maxWidth={420}>
            <Alert severity="info">
              Sandbox: there is no real Singpass here. Enter what Myinfo would return, for example a Myinfo test persona.
            </Alert>
            <TextField label="NRIC or FIN" value={nric} onChange={(e) => setNric(e.target.value)} required
              placeholder="S1234567D" error={!!fieldError(save.error, "nric")} helperText={fieldError(save.error, "nric")} />
            <TextField label="Full name as on NRIC" value={name} onChange={(e) => setName(e.target.value)} required
              autoComplete="name" error={!!fieldError(save.error, "name")} helperText={fieldError(save.error, "name")} />
            <Button type="submit" variant="contained" disabled={save.isPending || !nric.trim() || !name.trim()}>
              Continue with Singpass
            </Button>
          </Stack>
        )}
        {save.error && !fieldError(save.error, "nric") && !fieldError(save.error, "name") && <ErrorAlert error={save.error} />}
      </Box>
    </Section>
  );
}

interface BankFields { bank: string; account_name: string; account_number: string }

function BankInputs({ value, onChange, error, nameLocked }: {
  value: BankFields; onChange: (v: BankFields) => void; error: unknown; nameLocked?: string;
}) {
  return (
    <>
      <TextField select label="Bank" value={value.bank} required onChange={(e) => onChange({ ...value, bank: e.target.value })}
        error={!!fieldError(error, "bank")} helperText={fieldError(error, "bank")}>
        {BANKS.map((b) => <MenuItem key={b} value={b}>{b}</MenuItem>)}
      </TextField>
      <TextField label="Name on the account" value={value.account_name} required
        onChange={(e) => onChange({ ...value, account_name: e.target.value })}
        error={!!fieldError(error, "account_name")}
        helperText={fieldError(error, "account_name") ?? (nameLocked ? `Must be your own account, in the name ${nameLocked}` : undefined)} />
      <TextField label="Account number" value={value.account_number} required inputProps={{ inputMode: "numeric" }}
        onChange={(e) => onChange({ ...value, account_number: e.target.value })}
        error={!!fieldError(error, "account_number")} helperText={fieldError(error, "account_number")} />
    </>
  );
}

function GoLiveForm({ merchant, step }: { merchant: OwnMerchant; step: string }) {
  const personal = merchant.seller_type === "personal";
  const [bank, setBank] = useState<BankFields>({
    bank: "", account_name: personal ? merchant.identity?.name ?? "" : merchant.name, account_number: "",
  });
  const [uen, setUen] = useState(merchant.registration_number ?? "");
  const [website, setWebsite] = useState(merchant.website ?? "");
  const [confirmed, setConfirmed] = useState(false);
  const save = useSave<Record<string, unknown>>("/merchant/go-live");
  const submit = (e: FormEvent) => {
    e.preventDefault();
    save.mutate({ ...bank, website, confirmed, ...(personal ? {} : { registration_number: uen }) });
  };
  const ready = bank.bank && bank.account_name.trim() && bank.account_number.trim() && confirmed && (personal || uen.trim());
  const known = ["bank", "account_name", "account_number", "registration_number", "website"];
  const general = save.error && !known.some((f) => fieldError(save.error, f));
  return (
    <Section title={`${step}Where should we send your money?`}>
      <Box component="form" onSubmit={submit} noValidate>
        <Stack gap={2} maxWidth={420}>
          <BankInputs value={bank} onChange={setBank} error={save.error} nameLocked={personal ? merchant.identity?.name ?? "" : undefined} />
          {!personal && (
            <TextField label="Registration number (UEN)" value={uen} required placeholder="202612345K"
              onChange={(e) => setUen(e.target.value)}
              error={!!fieldError(save.error, "registration_number")}
              helperText={fieldError(save.error, "registration_number") ?? "No UEN? Sign up as a personal seller instead."} />
          )}
          <TextField label="Website or social media page (optional)" value={website} placeholder="https://instagram.com/yourshop"
            onChange={(e) => setWebsite(e.target.value)} error={!!fieldError(save.error, "website")}
            helperText={fieldError(save.error, "website")} />
          <FormControlLabel
            control={<Checkbox checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} />}
            label={<Typography variant="body2">These details are correct</Typography>} />
          <Button type="submit" variant="contained" disabled={save.isPending || !ready}>Send for checking</Button>
          {general && <ErrorAlert error={save.error} />}
        </Stack>
      </Box>
    </Section>
  );
}

function Limits({ merchant }: { merchant: OwnMerchant }) {
  const l = merchant.limits;
  if (!l) return null;
  const used = l.monthly_cap ? Math.min(100, (100 * l.used_this_month) / l.monthly_cap) : 0;
  return (
    <Section title="Your limits as a personal seller">
      {l.monthly_cap !== null && (
        <>
          <Row label="Live payments this month" value={`${money(l.used_this_month)} of ${money(l.monthly_cap)}`} />
          <LinearProgress variant="determinate" value={used} sx={{ my: 1, height: 8, borderRadius: 4 }}
            aria-label="Share of this month's limit used" />
        </>
      )}
      <Row label="Money waits before payout" value={`${l.payout_wait_days} days`} />
      <Typography variant="body2" color="text.secondary" mt={1}>
        You take payments with payment links and QR codes. API keys and webhooks come with a business account.
      </Typography>
    </Section>
  );
}

function Upgrade({ merchant }: { merchant: OwnMerchant }) {
  const live = merchant.live_status === "approved";
  const [form, setForm] = useState({ business_name: "", registration_number: "", website: "" });
  const [bank, setBank] = useState<BankFields>({ bank: "", account_name: "", account_number: "" });
  const save = useSave<Record<string, unknown>>("/merchant/upgrade");
  const submit = (e: FormEvent) => {
    e.preventDefault();
    save.mutate({ ...form, ...(live ? bank : {}) });
  };
  const ready = form.business_name.trim() && form.registration_number.trim()
    && (!live || (bank.bank && bank.account_name.trim() && bank.account_number.trim()));
  return (
    <Section title="Registered your business?">
      <Typography variant="body2" color="text.secondary" mb={2}>
        Move up to a business account. Your payments, links and balance stay where they are.
        {live ? " We check the UEN first; you keep selling meanwhile." : ""}
      </Typography>
      <Box component="form" onSubmit={submit} noValidate>
        <Stack gap={2} maxWidth={420}>
          <TextField label="Business name" value={form.business_name} required
            onChange={(e) => setForm({ ...form, business_name: e.target.value })} />
          <TextField label="Registration number (UEN)" value={form.registration_number} required
            onChange={(e) => setForm({ ...form, registration_number: e.target.value })}
            error={!!fieldError(save.error, "registration_number")} helperText={fieldError(save.error, "registration_number")} />
          <TextField label="Website or social media page (optional)" value={form.website}
            onChange={(e) => setForm({ ...form, website: e.target.value })} />
          {live && <BankInputs value={bank} onChange={setBank} error={save.error} />}
          <Button type="submit" variant="outlined" disabled={save.isPending || !ready}>Move up to business</Button>
          {save.error && !fieldError(save.error, "registration_number") && <ErrorAlert error={save.error} />}
        </Stack>
      </Box>
    </Section>
  );
}

export function GoLivePage() {
  const own = useOwn();
  const m = own.data;
  if (!m) return <><PageHeader title="Go live" /><ErrorAlert error={own.error} /></>;
  const status = m.live_status ?? "approved";
  const personal = m.seller_type === "personal";
  const pending = m.pending_request;
  const canSend = (status === "not_started" || status === "rejected") && !pending;
  const needsIdentity = personal && !m.identity?.verified;
  return (
    <>
      <PageHeader title="Go live" subtitle={personal ? "Personal seller · no UEN" : "Business"} />
      <Stack gap={2.5}>
        <Alert severity={status === "approved" ? "success" : status === "rejected" ? "warning" : "info"}
          action={<Badge label={STATUS[status].label} tone="dark" />}>
          {STATUS[status].text}
          {status === "rejected" && m.live_status_reason && <><br /><strong>Reason:</strong> {m.live_status_reason}</>}
        </Alert>
        {pending?.kind === "upgrade" && (
          <Alert severity="info">We are checking your move up to {pending.business_name} (UEN {pending.registration_number}).</Alert>
        )}
        {personal && m.identity?.verified && (
          <Section title="Your identity">
            <Row label="Name shoppers see" value={m.identity.name} />
            <Row label="NRIC" value={m.identity.nric} />
          </Section>
        )}
        {canSend && needsIdentity && <Identity />}
        {canSend && !needsIdentity && <GoLiveForm merchant={m} step={personal ? "2. " : ""} />}
        {m.payout_account && (
          <Section title="Payouts go to">
            <Row label="Bank" value={m.payout_account.bank} />
            <Row label="Account" value={`${m.payout_account.account_name} · ending ${m.payout_account.account_last4}`} />
          </Section>
        )}
        <Limits merchant={m} />
        {personal && !pending && <Upgrade merchant={m} />}
      </Stack>
    </>
  );
}
