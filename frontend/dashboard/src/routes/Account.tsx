// Signed-out account pages: D7 sign-up (v2: test mode first) and its email verification, and the
// forgot / reset password pages (FR-ACC-07 to FR-ACC-09, FR-MER-01).
// Emailed links carry their token in the URL fragment (#token=...), which browsers never send
// to a server; the page reads it once and removes it from the address bar.
import {
  Alert, Box, Button, Link as MuiLink, Stack, TextField, ToggleButton, ToggleButtonGroup, Typography,
} from "@mui/material";
import { useEffect, useState, type FormEvent } from "react";
import { Link as RouterLink } from "react-router-dom";
import { ApiError, post } from "../api/client";
import { Card, CodeInput, message } from "./SignIn";
import { Wordmark } from "../components/Wordmark";

/** The link's token, read once; the fragment is then removed from the address bar. */
function useLinkToken(): string {
  // The initialiser has no side effects: React may call it twice in development.
  const [token] = useState(() => new URLSearchParams(window.location.hash.slice(1)).get("token") ?? "");
  useEffect(() => {
    if (window.location.hash) {
      window.history.replaceState(window.history.state, "", window.location.pathname + window.location.search);
    }
  }, []);
  return token;
}

function SignInLink({ text = "Back to sign in" }: { text?: string }) {
  return <MuiLink component={RouterLink} to="/login" variant="body2">{text}</MuiLink>;
}

function fieldError(error: unknown, field: string): string | undefined {
  return error instanceof ApiError && error.body?.error?.param === field ? error.message : undefined;
}

// --- D7 Sign up (v2 test-mode sign-up, docs/v2/SIGN-UP.md) -------------------------------------
// A name, an email and a password. Test mode opens as soon as the email is verified; the UEN,
// bank account and the one administrator check come later, at go-live.

const STEPS = [
  "Verify your email from the link we send",
  "Sign in and try everything in test mode straight away",
  "When you are ready for real payments, add your bank account and we check it once",
];

function WhatHappensNext({ children }: { children?: React.ReactNode }) {
  return (
    <Box>
      <Typography variant="overline" color="text.secondary">What happens next</Typography>
      <Box component="ol" sx={{ pl: 2.5, mt: 0.5, mb: 2 }}>
        {STEPS.map((s) => <Typography component="li" variant="body2" key={s} sx={{ mb: 0.5 }}>{s}</Typography>)}
      </Box>
      {children}
    </Box>
  );
}

type SellerType = "business" | "personal";

export function Register() {
  const [sellerType, setSellerType] = useState<SellerType>("business");
  const [form, setForm] = useState({ business_name: "", email: "", password: "" });
  const [confirmPassword, setConfirmPassword] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [sent, setSent] = useState("");
  const [busy, setBusy] = useState(false);
  const mismatch = confirmPassword !== "" && confirmPassword !== form.password;
  const personal = sellerType === "personal";

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (mismatch) return;
    setBusy(true);
    setError(null);
    try {
      const reply = await post<{ message: string }>("/register", { ...form, seller_type: sellerType });
      setSent(reply.message);
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  };

  const field = (name: keyof typeof form, label: string, extra: Record<string, unknown> = {}) => (
    <TextField
      label={label} value={form[name]} required fullWidth
      onChange={(e) => setForm({ ...form, [name]: e.target.value })}
      error={!!fieldError(error, name)} helperText={fieldError(error, name)} {...extra}
    />
  );
  const general = !!error && !(error instanceof ApiError && error.body?.error?.param
    && error.body.error.param in form);

  return (
    <Card maxWidth={900}>
      <Box sx={{ display: "grid", gap: 4, gridTemplateColumns: { xs: "minmax(0, 1fr)", md: "3fr 2fr" } }}>
        <Box>
          <Wordmark />
          <Typography variant="h5" component="h1" mt={2}>Start selling with SecurePay</Typography>
          <Typography color="text.secondary" variant="body2" mt={0.5} mb={3}>
            Sign up in a minute and try payments in test mode. No UEN or bank details yet.
          </Typography>
          {sent ? (
            <Stack gap={2}>
              <Alert severity="success" role="status">{sent}</Alert>
              <Typography variant="body2" color="text.secondary">
                No email? Check the spam folder. The link works once; if it expires, sign up again.
              </Typography>
              <SignInLink />
            </Stack>
          ) : (
            <Box component="form" onSubmit={submit} noValidate>
              <Typography variant="body2" fontWeight={600} mb={1} id="seller-type-label">I am selling as</Typography>
              <ToggleButtonGroup exclusive fullWidth size="small" value={sellerType} aria-labelledby="seller-type-label"
                onChange={(_, value: SellerType | null) => value && setSellerType(value)} sx={{ mb: 1 }}>
                <ToggleButton value="business">A registered business</ToggleButton>
                <ToggleButton value="personal">Myself, no UEN</ToggleButton>
              </ToggleButtonGroup>
              <Typography variant="body2" color="text.secondary" mb={2}>
                {personal
                  ? "For home businesses and side hustles. You confirm who you are with Singpass before going live, and shoppers see your name as on your NRIC."
                  : "You give your UEN when you go live."}
              </Typography>
              <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: { xs: "minmax(0, 1fr)", sm: "1fr 1fr" } }}>
                <Box sx={{ gridColumn: { sm: "1 / -1" } }}>
                  {field("business_name", personal ? "Your name" : "Business name",
                    { autoFocus: true, autoComplete: personal ? "name" : "organization" })}
                </Box>
                <Box sx={{ gridColumn: { sm: "1 / -1" } }}>
                  {field("email", "Email", { type: "email", autoComplete: "email" })}
                </Box>
                {field("password", "Password", { type: "password", autoComplete: "new-password",
                  helperText: fieldError(error, "password") ?? "At least 12 characters" })}
                <TextField label="Confirm password" type="password" autoComplete="new-password" required fullWidth
                  value={confirmPassword} onChange={(e) => setConfirmPassword(e.target.value)}
                  error={mismatch} helperText={mismatch ? "The passwords do not match." : undefined} />
              </Box>
              {personal && (
                <Alert severity="info" sx={{ mt: 2 }}>
                  Selling from home? HDB and URA allow small home businesses that do not disturb
                  neighbours: no signboards, no staff who do not live with you, and no customers
                  queueing at your door. Food sold from home must also follow SFA&apos;s home-based
                  food rules.
                </Alert>
              )}
              <Button type="submit" variant="contained" size="large" fullWidth sx={{ mt: 2 }}
                disabled={busy || mismatch || !confirmPassword}>
                Sign up
              </Button>
              {general && <Alert severity="error" role="alert" sx={{ mt: 2 }}>{message(error)}</Alert>}
              <Typography variant="body2" textAlign="center" mt={2}>
                Already have an account? <SignInLink text="Sign in" />
              </Typography>
            </Box>
          )}
        </Box>
        <Box sx={{ borderLeft: { md: 1 }, borderColor: { md: "divider" }, pl: { md: 4 } }}>
          <WhatHappensNext />
        </Box>
      </Box>
    </Card>
  );
}

interface Verified {
  merchant: { id: string; name: string; status: string; seller_type?: string; live_status?: string };
  email: string;
}

// A verification link works once, so the request is sent once per page load even if React
// runs the effect twice (development StrictMode).
const verifying = new Map<string, Promise<Verified>>();
function verifyOnce(token: string): Promise<Verified> {
  if (!verifying.has(token)) verifying.set(token, post<Verified>("/register/verify", { token }));
  return verifying.get(token)!;
}

export function VerifyEmail() {
  const token = useLinkToken();
  const [state, setState] = useState<{ done?: Verified; error?: unknown }>({});

  useEffect(() => {
    if (!token) {
      setState({ error: new Error("missing") });
      return;
    }
    verifyOnce(token).then((done) => setState({ done }), (error) => setState({ error }));
  }, [token]);

  return (
    <Card maxWidth={520}>
      <Wordmark />
      {state.done ? (
        <>
          <Typography variant="h5" component="h1" mt={2}>You are in</Typography>
          <Typography variant="body2" mt={1}>
            Your email is verified. Sign in to try {state.done.merchant.name} in test mode now: make a payment link
            and pay it with a test card. Nobody needs to approve anything until you go live.
          </Typography>
          <Box mt={3}><WhatHappensNext /></Box>
          <Button component={RouterLink} to="/login" variant="contained" fullWidth>Sign in</Button>
        </>
      ) : state.error ? (
        <>
          <Typography variant="h5" component="h1" mt={2}>Link not valid</Typography>
          <Alert severity="error" sx={{ my: 2 }}>
            {state.error instanceof ApiError ? state.error.message : "This link is incomplete. Open it from the email again."}
          </Alert>
          <Typography variant="body2" color="text.secondary" mb={2}>
            Verification links work once, for 24 hours. If yours has expired, register again.
          </Typography>
          <Stack direction="row" gap={2}>
            <MuiLink component={RouterLink} to="/register" variant="body2">Register again</MuiLink>
            <SignInLink />
          </Stack>
        </>
      ) : (
        <Typography mt={2}>Checking your link…</Typography>
      )}
    </Card>
  );
}

// --- Forgot / reset password ---------------------------------------------------------------

export function ForgotPassword() {
  const [email, setEmail] = useState("");
  const [sent, setSent] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      setSent((await post<{ message: string }>("/auth/password-reset", { email })).message);
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card>
      <Wordmark />
      <Typography variant="h5" component="h1" mt={2}>Reset your password</Typography>
      {sent ? (
        <Stack gap={2} mt={2}>
          <Alert severity="success" role="status">{sent}</Alert>
          <SignInLink />
        </Stack>
      ) : (
        <Box component="form" onSubmit={submit} noValidate>
          <Typography color="text.secondary" variant="body2" mt={1} mb={3}>
            Enter the email address of your dashboard account and we will send you a link to choose a new password.
          </Typography>
          <Stack gap={2}>
            <TextField label="Email" type="email" autoComplete="username" value={email} required autoFocus
              onChange={(e) => setEmail(e.target.value)} />
            <Button type="submit" variant="contained" size="large" disabled={busy || !email.includes("@")}>
              Send reset link
            </Button>
            {error ? <Alert severity="error" role="alert">{message(error)}</Alert> : null}
            <SignInLink />
          </Stack>
        </Box>
      )}
    </Card>
  );
}

export function ResetPassword() {
  const token = useLinkToken();
  const [link, setLink] = useState<{ email: string; mfa_required: boolean } | null>(null);
  const [linkError, setLinkError] = useState<unknown>(null);
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [code, setCode] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [done, setDone] = useState(false);
  const [busy, setBusy] = useState(false);
  const mismatch = confirm !== "" && confirm !== password;

  useEffect(() => {
    if (!token) {
      setLinkError(new Error("missing"));
      return;
    }
    post<{ email: string; mfa_required: boolean }>("/auth/password-reset/check", { token })
      .then(setLink, setLinkError);
  }, [token]);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await post("/auth/password-reset/confirm", { token, password, code: link?.mfa_required ? code : undefined });
      setDone(true);
    } catch (err) {
      setError(err);
      setCode("");
      if (err instanceof ApiError && (err.code === "link_invalid" || err.code === "account_locked")) setLinkError(err);
    } finally {
      setBusy(false);
    }
  };

  let body: React.ReactNode;
  if (done) {
    body = (
      <Stack gap={2} mt={2}>
        <Alert severity="success" role="status">
          Your password has been changed and every signed-in session has ended. Sign in with the new password.
        </Alert>
        <Button component={RouterLink} to="/login" variant="contained">Sign in</Button>
      </Stack>
    );
  } else if (linkError) {
    body = (
      <Stack gap={2} mt={2}>
        <Alert severity="error">
          {linkError instanceof ApiError ? linkError.message : "This link is incomplete. Open it from the email again."}
        </Alert>
        <MuiLink component={RouterLink} to="/forgot-password" variant="body2">Ask for a new link</MuiLink>
        <SignInLink />
      </Stack>
    );
  } else if (!link) {
    body = <Typography mt={2}>Checking your link…</Typography>;
  } else {
    body = (
      <Box component="form" onSubmit={submit} noValidate>
        <Typography color="text.secondary" variant="body2" mt={1} mb={3}>
          Choose a new password for {link.email}. Every signed-in session will end.
        </Typography>
        <Stack gap={2}>
          <TextField label="New password" type="password" autoComplete="new-password" value={password} required autoFocus
            onChange={(e) => setPassword(e.target.value)}
            error={!!fieldError(error, "password")} helperText={fieldError(error, "password") ?? "At least 12 characters"} />
          <TextField label="Confirm new password" type="password" autoComplete="new-password" value={confirm} required
            onChange={(e) => setConfirm(e.target.value)}
            error={mismatch} helperText={mismatch ? "The passwords do not match." : undefined} />
          {link.mfa_required && (
            <Box>
              <Typography variant="body2" textAlign="center">Confirm with the 6-digit code from your authenticator app</Typography>
              <CodeInput value={code} onChange={setCode} autoFocus={false} />
            </Box>
          )}
          <Button type="submit" variant="contained" size="large"
            disabled={busy || !password || mismatch || !confirm || (link.mfa_required && code.length !== 6)}>
            Change password
          </Button>
          {error && !fieldError(error, "password") ? <Alert severity="error" role="alert">{message(error)}</Alert> : null}
        </Stack>
      </Box>
    );
  }

  return (
    <Card>
      <Wordmark />
      <Typography variant="h5" component="h1" mt={2}>Choose a new password</Typography>
      {body}
    </Card>
  );
}
