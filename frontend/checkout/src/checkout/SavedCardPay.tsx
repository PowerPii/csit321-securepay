import { useState, type FormEvent } from "react";
import { ApiError, getSession, payWithSavedCard, savedCardOptions, type CheckoutSavedCard } from "../api";
import { brandName, money } from "../format";
import { PasskeyCancelled, signWithPasskey } from "../passkeys";
import { ConsentBox } from "../Privacy";
import { Field } from "../ui";
import { LockIcon } from "./icons";
import type { SessionFormProps } from "./session";

const LOST_REPLY =
  "We lost the connection while sending your payment, so it may still go through. Reload this page to see the result before you do anything else. Paying again on this page won't charge you twice.";

/** v2 network tokens: pay with a saved card, approved by the passkey it is bound to. */
export function SavedCardPay({
  sessionId, session, onUpdate, cards, email, setEmail, onUseNew, formError,
}: SessionFormProps & {
  formError?: string;
  cards: CheckoutSavedCard[];
  email: string;
  setEmail: (v: string) => void;
  onUseNew: () => void;
}) {
  const [chosen, setChosen] = useState(cards[0]?.id ?? "");
  const [consent, setConsent] = useState(false);
  const [errors, setErrors] = useState<Record<string, string>>(formError ? { form: formError } : {});
  const [busy, setBusy] = useState(false);

  async function onPay(ev: FormEvent) {
    ev.preventDefault();
    const found: Record<string, string> = {};
    if (session.email_required && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) found.email = "Enter a valid email address.";
    if (!chosen) found.form = "Choose a saved card.";
    if (!consent) found.privacy_consent = "Agree to the privacy notice to pay.";
    setErrors(found);
    if (Object.keys(found).length || busy) return;
    setBusy(true);
    const shown = { amount: session.amount, currency: session.currency };
    let credential: Record<string, unknown>;
    try {
      const { options } = await savedCardOptions(sessionId, chosen);
      credential = await signWithPasskey(options);
    } catch (err) {
      setErrors({ form: err instanceof PasskeyCancelled ? "Nothing was paid. Approve with your passkey to pay."
        : err instanceof ApiError ? err.message : "Something went wrong." });
      setBusy(false);
      return;
    }
    onUpdate(session, true);
    try {
      onUpdate(await payWithSavedCard(sessionId, {
        ...shown, saved_card: chosen, credential, privacy_consent: true,
        ...(session.email_required ? { email } : {}),
      }));
    } catch (err) {
      const e = err instanceof ApiError ? err : new ApiError(0, "unknown_error", "Something went wrong.");
      const unsure = e.status === 0 || (e.status >= 500 && e.code !== "issuer_unavailable");
      const message = unsure ? LOST_REPLY : e.message;
      getSession(sessionId)
        .then((s) => onUpdate(s, false, s.result === "open" ? message : undefined))
        .catch(() => onUpdate(session, false, message));
    }
  }

  return (
    <form className="form" onSubmit={onPay} noValidate aria-labelledby="saved-card-title">
      <h2 id="saved-card-title" className="small">Pay with a saved card</h2>
      {errors.form && <p className="alert" role="alert">{errors.form}</p>}
      {session.email_required && (
        <Field label="Email (for your receipt)" error={errors.email} id="saved-email">
          <input id="saved-email" type="email" autoComplete="email" placeholder="you@example.com"
            value={email} onChange={(e) => setEmail(e.target.value)} />
        </Field>
      )}
      <fieldset className="saved-cards">
        <legend className="sr-only">Saved cards</legend>
        {cards.map((c) => (
          <label key={c.id} className="saved-card">
            <input type="radio" name="saved-card" value={c.id} checked={chosen === c.id}
              onChange={() => setChosen(c.id)} />
            <span className={`card-chip ${c.brand}`}>{brandName(c.brand)}</span>
            <span>•••• {c.last4}</span>
            <span className="muted tiny">
              {String(c.expiry_month).padStart(2, "0")}/{String(c.expiry_year % 100).padStart(2, "0")}
              {c.device ? ` · passkey "${c.device}"` : ""}
            </span>
          </label>
        ))}
      </fieldset>
      <ConsentBox id="saved-privacy-consent" checked={consent} onChange={setConsent} error={errors.privacy_consent}>
        I agree that SecurePay uses my details to process and protect this payment, as the privacy notice says.
      </ConsentBox>
      <button className="btn primary with-lock" type="submit" disabled={busy}>
        <span className="pay-label"><LockIcon /> {busy ? "Waiting for your passkey…" : `Pay ${money(session.amount, session.currency)} with passkey`}</span>
      </button>
      <p className="muted tiny">
        Your bank pays with a network token for this card, never the card number, and only from
        the device with its passkey.
      </p>
      <button className="link" type="button" onClick={onUseNew}>Pay with another card</button>
    </form>
  );
}
