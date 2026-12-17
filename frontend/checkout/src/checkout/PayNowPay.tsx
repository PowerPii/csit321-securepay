// v2 simulated PayNow (docs/v2/PAYNOW.md): the shopper scans a QR and pays from their
// Kopi Bank sandbox account. Nothing here talks to real PayNow or a real bank.
import { useEffect, useRef, useState, type FormEvent } from "react";
import { ApiError, cancelPayNow, checkPayNow, getSession, startPayNow } from "../api";
import { countdown, money } from "../format";
import { ConsentBox } from "../Privacy";
import { Field } from "../ui";
import { useSessionExpiry, type SessionFormProps } from "./session";

/** How often the page asks whether the shopper has paid at the bank. */
export const PAYNOW_POLL_MS = 4_000;

export const PAYNOW_NAME = "PayNow (Kopi Bank, simulated)";

/** Email (when the shop needs one) and consent, then the QR. */
export function PayNowStart({ sessionId, session, onUpdate, email, setEmail }: SessionFormProps & {
  email: string;
  setEmail: (v: string) => void;
}) {
  const [consent, setConsent] = useState(false);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);

  async function onSubmit(ev: FormEvent) {
    ev.preventDefault();
    const found: Record<string, string> = {};
    if (session.email_required && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) found.email = "Enter a valid email address.";
    if (!consent) found.privacy_consent = "Agree to the privacy notice to pay.";
    setErrors(found);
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
      <p className="small">
        Scan a QR with your Kopi Bank app and pay there. This page carries on by itself once you have paid.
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
      <ConsentBox id="paynow-privacy-consent" checked={consent} onChange={setConsent} error={errors.privacy_consent}>
        I agree that SecurePay uses my details to process and protect this payment, as the privacy notice says.
      </ConsentBox>
      <button className="btn primary" type="submit" disabled={busy}>
        {busy ? "Getting the QR…" : "Show PayNow QR"}
      </button>
      <p className="muted tiny">Simulated PayNow in the Kopi Bank sandbox: no real money moves.</p>
    </form>
  );
}

/** The QR, asked about every few seconds until the shopper has paid at the bank. */
export function PayNowWaiting({ sessionId, session, onUpdate }: SessionFormProps) {
  const now = useSessionExpiry({ sessionId, session, onUpdate });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const update = useRef(onUpdate);
  update.current = onUpdate;
  const qr = session.paynow;

  useEffect(() => {
    let live = true;
    const t = window.setInterval(() => {
      checkPayNow(sessionId)
        .then((s) => { if (live) update.current(s); })
        .catch(() => undefined); // the bank was slow: ask again next time
    }, PAYNOW_POLL_MS);
    return () => { live = false; window.clearInterval(t); };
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
        Scan it with your phone, or{" "}
        {qr.bank_url ? <a href={qr.bank_url} target="_blank" rel="noopener noreferrer">open {qr.bank}</a> : <>open {qr.bank}</>}{" "}
        on this device, sign in and tap Pay. Reference {qr.reference}.
      </p>
      <p className="muted small" role="status">
        Waiting for your payment…
      </p>
      {error && <p className="alert" role="alert">{error}</p>}
      <button type="button" className="btn secondary" onClick={payByCard} disabled={busy}>
        {busy ? "One moment…" : "Pay by card instead"}
      </button>
      <p className="muted tiny">
        {/* Updates every second, so it is not a live region. */}
        The QR ends in {countdown(qr.expires_at, now)} · Simulated PayNow in the Kopi Bank sandbox: no real money moves.
      </p>
    </div>
  );
}
