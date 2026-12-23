// v2 simulated PayNow (docs/v2/PAYNOW.md): the shopper scans a QR and pays from their
// Kopi Bank sandbox account. Nothing here talks to real PayNow or a real bank.
import { useEffect, useRef, useState, type FormEvent } from "react";
import { ApiError, cancelPayNow, checkPayNow, getSession, startPayNow, type Session } from "../api";
import { countdown, money } from "../format";
import { ConsentBox } from "../Privacy";
import { ErrorSummary, Field, fieldErrorCount } from "../ui";
import { useSessionExpiry, type SessionFormProps } from "./session";

/** How often the page asks whether the shopper has paid at the bank. */
export const PAYNOW_POLL_MS = 4_000;

export const PAYNOW_NAME = "PayNow";

/** Email (when the shop needs one) and consent, then the QR. */
export function PayNowStart({ sessionId, session, onUpdate, email, setEmail }: SessionFormProps & {
  email: string;
  setEmail: (v: string) => void;
}) {
  const [consent, setConsent] = useState(false);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [attempt, setAttempt] = useState(0);
  const [busy, setBusy] = useState(false);

  async function onSubmit(ev: FormEvent) {
    ev.preventDefault();
    const found: Record<string, string> = {};
    if (session.email_required && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) found.email = "Enter a valid email address.";
    if (!consent) found.privacy_consent = "Agree to the privacy notice to pay.";
    setErrors(found);
    if (fieldErrorCount(found)) setAttempt((n) => n + 1);
    if (Object.keys(found).length || busy) return;
    setBusy(true);
    try {
      onUpdate(await startPayNow(sessionId, {
        amount: session.amount,
        currency: session.currency,
        privacy_consent: true,
        ...(session.email_required ? { email } : {}),
      }));
    } catch (err) {
      const e = err instanceof ApiError ? err : new ApiError(0, "unknown_error", "Something went wrong.");
      if (e.status === 410 || e.status === 409) {
        getSession(sessionId).then((s) => onUpdate(s)).catch(() => undefined);
        return;
      }
      const field = e.param === "email" || e.param === "privacy_consent" ? e.param : "form";
      setErrors({ [field]: e.status === 503 ? "Kopi Bank isn't answering right now. Try again in a moment, or pay by card." : e.message });
      setBusy(false);
    }
  }

  return (
    <form className="form" onSubmit={onSubmit} noValidate aria-labelledby="paynow-form-title">
      <h1 id="paynow-form-title" className="sr-only">Pay {money(session.amount, session.currency)} to {session.merchant.name} by PayNow</h1>
      {errors.form && <p className="alert" role="alert">{errors.form}</p>}
      <ErrorSummary count={fieldErrorCount(errors)} attempt={attempt} />
      <p className="small">
        You'll get a PayNow QR code to scan with Scan and Pay in your Kopi Bank app. This page carries on by itself
        once you have paid.
      </p>
      {session.email_required ? (
        <Field label="Email (for your receipt)" error={errors.email} id="paynow-email">
          <input id="paynow-email" type="email" autoComplete="email" placeholder="you@example.com"
            value={email} onChange={(e) => setEmail(e.target.value)} />
        </Field>
      ) : (
        session.customer_email_masked && (
          <p className="muted small">Receipt to {session.customer_email_masked}</p>
        )
      )}
      <ConsentBox id="paynow-agree" checked={consent} onChange={setConsent} error={errors.privacy_consent}>
        I agree that SecurePay uses my details to process and protect this payment, as the privacy notice says.
      </ConsentBox>
      <button className="btn primary" type="submit" disabled={busy}>
        {busy ? "Getting the QR…" : "Show PayNow QR"}
      </button>
    </form>
  );
}

/** The QR, asked about every few seconds until the shopper has paid at the bank.
 *  `onServerUpdate` gets what the page's own checks found (paid, or the code ended);
 *  "Pay by card instead" goes to `onUpdate`. */
export function PayNowWaiting({ sessionId, session, onUpdate, onServerUpdate = onUpdate }: SessionFormProps & {
  onServerUpdate?: (session: Session) => void;
}) {
  const now = useSessionExpiry({ sessionId, session, onUpdate: onServerUpdate });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const update = useRef(onServerUpdate);
  update.current = onServerUpdate;
  const qr = session.paynow;

  useEffect(() => {
    // One check at a time: the next starts PAYNOW_POLL_MS after the last reply, so a slow
    // bank never piles up requests. Coming back to the tab (after paying in the bank app)
    // checks at once instead of waiting for the timer.
    let live = true;
    let asking = false;
    let timer: number | undefined;
    const check = () => {
      if (!live || asking) return;
      window.clearTimeout(timer);
      asking = true;
      checkPayNow(sessionId)
        .then((s) => { if (live) update.current(s); })
        .catch(() => undefined) // the bank was slow: ask again next time
        .finally(() => {
          asking = false;
          if (live) timer = window.setTimeout(check, PAYNOW_POLL_MS);
        });
    };
    const onVisible = () => { if (document.visibilityState === "visible") check(); };
    timer = window.setTimeout(check, PAYNOW_POLL_MS);
    document.addEventListener("visibilitychange", onVisible);
    window.addEventListener("focus", check);
    return () => {
      live = false;
      window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVisible);
      window.removeEventListener("focus", check);
    };
  }, [sessionId]);

  async function payByCard() {
    setBusy(true);
    setError(null);
    try {
      // If the shopper paid just now, the answer is that payment going ahead, not the card form.
      onUpdate(await cancelPayNow(sessionId));
    } catch (err) {
      const e = err instanceof ApiError ? err : null;
      setError(e && e.status !== 503 ? e.message : "Kopi Bank isn't answering right now, so the QR is still open. Try again in a moment.");
      setBusy(false);
    }
  }

  if (!qr) return null;
  return (
    <div className="paynow-wait">
      <h1>Scan to pay with PayNow</h1>
      <p className="muted">{money(session.amount, session.currency)} to {session.merchant.name}</p>
      {qr.qr_svg && (
        <img className="paynow-qr" src={qr.qr_svg} width={220} height={220}
          alt={`PayNow QR code for ${money(session.amount, session.currency)} to ${session.merchant.name}`} />
      )}
      <p className="small">
        Open your {qr.bank} app, tap Pay, then Scan and Pay, and scan this code. Reference {qr.reference}.
      </p>
      {qr.bank_url && (
        <p className="muted tiny">
          Paying on this device?{" "}
          <a href={qr.bank_url} target="_blank" rel="noopener noreferrer">Open {qr.bank}</a> instead.
        </p>
      )}
      <p className="muted small" role="status">
        Waiting for your payment…
      </p>
      {error && <p className="alert" role="alert">{error}</p>}
      <button type="button" className="btn secondary" onClick={payByCard} disabled={busy}>
        {busy ? "One moment…" : "Pay by card instead"}
      </button>
      <p className="muted tiny">
        {/* Updates every second, so it is not a live region. */}
        The QR ends in {countdown(qr.expires_at, now)}.
      </p>
    </div>
  );
}
