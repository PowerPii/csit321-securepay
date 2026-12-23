import { useEffect, useState, type FormEvent } from "react";
import { getMe, type Customer } from "../accountApi";
import { addCard, ApiError, getSavedCards, getSession, submit, type CheckoutSavedCard } from "../api";
import { brandName, cardBrand, countdown, digitsOnly, expiryPassed, formatCardNumber, formatExpiry, kopiBankCard, luhnOk, money, parseExpiry } from "../format";
import { passkeysSupported } from "../passkeys";
import { ConsentBox } from "../Privacy";
import { ErrorSummary, Field, fieldErrorCount, invalidProps } from "../ui";
import { LockIcon } from "./icons";
import { PayNowStart } from "./PayNowPay";
import { SavedCardPay } from "./SavedCardPay";
import { useSessionExpiry, type SessionFormProps } from "./session";

const LOST_REPLY =
  "We lost the connection while sending your payment, so it may still go through. Reload this page to see the result before you do anything else. Paying again on this page won't charge you twice.";

export function CardForm({
  sessionId,
  session,
  onUpdate,
  formError,
  notice,
}: SessionFormProps & { formError?: string; notice?: string }) {
  const [email, setEmail] = useState("");
  const [number, setNumber] = useState("");
  const [expiry, setExpiry] = useState("");
  const [cvc, setCvc] = useState("");
  // Optional and never sent: it is here for the browser's card autofill, as in the wireframe.
  const [name, setName] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>(formError ? { form: formError } : {});
  const [attempt, setAttempt] = useState(0);
  const [busy, setBusy] = useState(false);
  const now = useSessionExpiry({ sessionId, session, onUpdate });
  const [customer, setCustomer] = useState<Customer | null>(null);
  const [consent, setConsent] = useState(false);
  // v2 network tokens: a signed-in shopper's saved cards, paid with their passkey.
  const [savedCards, setSavedCards] = useState<CheckoutSavedCard[]>([]);
  const [useNewCard, setUseNewCard] = useState(false);
  // v2 simulated PayNow (docs/v2/PAYNOW.md): SGD payments only.
  const [method, setMethod] = useState<"card" | "paynow">("card");
  const paynowOffered = session.currency === "SGD" && session.payment_method !== undefined;
  const digits = digitsOnly(number);
  const brand = cardBrand(digits);
  // Live payments take only Kopi Bank's cards (gateway/apps/vault/accepted.py, same wording):
  // say so as soon as the first six digits show another card, not after Pay.
  const notAccepted = paynowOffered
    ? "This card can't be used here. Pay with a Kopi Bank card, or with PayNow."
    : "This card can't be used here. Pay with a Kopi Bank card.";
  const wrongBank = session.livemode === true && digits.length >= 6 && !kopiBankCard(digits);
  // A refusal from Pay goes once the number is changed to a Kopi Bank card.
  const staleRefusal = session.livemode === true && errors.number === notAccepted && !wrongBank;
  const numberError = (staleRefusal ? undefined : errors.number) ?? (wrongBank ? notAccepted : undefined);

  useEffect(() => {
    // Signed in to a SecurePay account on this browser (C10): the payment joins its history
    // (FR-ACC-04) and the receipt email is filled in. Signed out, nothing changes.
    let live = true;
    getMe()
      .then((c) => {
        if (!live) return;
        setCustomer(c);
        setEmail((e) => e || c.email);
        if (passkeysSupported()) {
          getSavedCards(sessionId).then((r) => { if (live) setSavedCards(r.data); }).catch(() => undefined);
        }
      })
      .catch(() => undefined);
    return () => { live = false; };
  }, [sessionId]);

  function check(): Record<string, string> {
    const e: Record<string, string> = {};
    if (session.email_required && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) e.email = "Enter a valid email address.";
    if (!luhnOk(digits)) e.number = "Enter a valid card number.";
    else if (wrongBank) e.number = notAccepted;
    const exp = parseExpiry(expiry);
    if (!exp) e.expiry = "Enter the expiry date as MM / YY.";
    else if (expiryPassed(exp)) e.expiry = "This card has expired. Check the expiry date, or use another card.";
    if (!/^\d{3,4}$/.test(cvc)) e.cvc = "Enter the 3 or 4 digit security code.";
    if (!consent) e.privacy_consent = "Tick the box above to agree to the privacy notice, then press Pay.";
    return e;
  }

  async function onSubmit(ev: FormEvent) {
    ev.preventDefault();
    const found = check();
    setErrors(found);
    if (fieldErrorCount(found)) setAttempt((n) => n + 1);
    if (Object.keys(found).length || busy) return;
    const exp = parseExpiry(expiry)!;
    setBusy(true);
    let current = session;
    const shown = { amount: session.amount, currency: session.currency };
    try {
      current = await addCard(sessionId, {
        number: digitsOnly(number),
        expiry_month: exp.month,
        expiry_year: exp.year,
        cvc,
        privacy_consent: true,
        ...shown,
        ...(session.email_required ? { email } : {}),
      });
    } catch (err) {
      const e = err instanceof ApiError ? err : new ApiError(0, "unknown_error", "Something went wrong.");
      if (e.status === 410 || e.status === 409) {
        getSession(sessionId).then((s) => onUpdate(s)).catch(() => undefined);
        return;
      }
      const field = { expiry_month: "expiry", expiry_year: "expiry", amount: "form", currency: "form" }[e.param ?? ""]
        ?? e.param ?? "form";
      setErrors({ [field]: e.message });
      setBusy(false);
      return;
    }
    // The card is in the vault; from here the form is replaced by "Checking your payment".
    onUpdate(current, true);
    try {
      onUpdate(await submit(sessionId, shown));
    } catch (err) {
      const e = err instanceof ApiError ? err : new ApiError(0, "unknown_error", "Something went wrong.");
      // Reload: the payment may have gone ahead even if this reply was lost. If we can't tell,
      // say so: "try again" here would read as an invitation to pay twice. (Submitting this
      // checkout again is safe, it is the same payment, but the customer can't know that.)
      const unsure = e.status === 0 || e.status >= 500;
      const message = unsure ? LOST_REPLY : e.message;
      getSession(sessionId)
        .then((s) => onUpdate(s, false, s.result === "open" ? message : undefined))
        .catch(() => onUpdate(current, false, message));
    }
  }

  // Everything on the right panel sits in one column (.pay-col): the panel lays its children
  // out in a row, so the Card/PayNow buttons used to land beside the form, not above it.
  if (savedCards.length > 0 && !useNewCard) {
    return (
      <div className="pay-col">
        <h1 className="sr-only">Pay {money(session.amount, session.currency)} to {session.merchant.name}</h1>
        {customer && (
          <p className="muted small" role="status">
            Signed in as {customer.full_name}. This payment will appear in your payment history.
          </p>
        )}
        <SavedCardPay sessionId={sessionId} session={session} onUpdate={onUpdate} cards={savedCards}
          email={email} setEmail={setEmail} onUseNew={() => setUseNewCard(true)} formError={formError} />
      </div>
    );
  }

  const methods = paynowOffered && (
    <div className="pay-methods" role="group" aria-label="How to pay">
      <button type="button" className={`method${method === "card" ? " on" : ""}`} aria-pressed={method === "card"}
        onClick={() => setMethod("card")}>Card</button>
      <button type="button" className={`method${method === "paynow" ? " on" : ""}`} aria-pressed={method === "paynow"}
        onClick={() => setMethod("paynow")}>PayNow</button>
    </div>
  );

  if (paynowOffered && method === "paynow") {
    return (
      <div className="pay-col">
        {methods}
        <PayNowStart sessionId={sessionId} session={session} onUpdate={onUpdate} email={email} setEmail={setEmail} />
        <a className="cancel-link" href={session.return_url}>
          Cancel and return to {session.merchant.name}
        </a>
      </div>
    );
  }

  return (
    <div className="pay-col">
    {methods}
    <form className="form" onSubmit={onSubmit} noValidate aria-labelledby="card-form-title">
      <h1 id="card-form-title" className="sr-only">Pay {money(session.amount, session.currency)} to {session.merchant.name} by card</h1>
      {errors.form && <p className="alert" role="alert">{errors.form}</p>}
      {notice && !errors.form && <p className="box grey small" role="status">{notice}</p>}
      <ErrorSummary count={fieldErrorCount(errors)} attempt={attempt} />
      {customer && (
        <p className="muted small" role="status">
          Signed in as {customer.full_name}. This payment will appear in your payment history.
        </p>
      )}
      {session.email_required ? (
        <Field label="Email (for your receipt)" error={errors.email} id="email">
          <input id="email" type="email" autoComplete="email" placeholder="you@example.com"
            value={email} onChange={(e) => setEmail(e.target.value)} />
        </Field>
      ) : (
        session.customer_email_masked && (
          <p className="muted small">Receipt to {session.customer_email_masked}</p>
        )
      )}
      <Field label="Card number" error={numberError} id="number">
        <div className="card-input">
          <input id="number" inputMode="numeric" autoComplete="cc-number" placeholder="1234 5678 9012 3456"
            {...invalidProps("number", numberError, "card-brands")}
            value={number} onChange={(e) => setNumber(formatCardNumber(e.target.value))} />
          {brand && <span className={`card-chip ${brand}`} data-testid="card-brand">{brandName(brand)}</span>}
        </div>
        <span id="card-brands" className="card-brands muted tiny">
          {session.livemode ? (
            <><span className="card-chip visa">Visa</span> Kopi Bank cards</>
          ) : (
            <>
              <span className="card-chip visa">Visa</span>
              <span className="card-chip mastercard">Mastercard</span>
            </>
          )}
        </span>
      </Field>
      <div className="pair">
        <Field label="Expiry" error={errors.expiry} id="expiry">
          <input id="expiry" inputMode="numeric" autoComplete="cc-exp" placeholder="MM / YY"
            value={expiry} onChange={(e) => setExpiry(formatExpiry(e.target.value))} />
        </Field>
        <Field label="CVV" error={errors.cvc} id="cvc">
          <input id="cvc" inputMode="numeric" autoComplete="cc-csc" placeholder="123" maxLength={4}
            value={cvc} onChange={(e) => setCvc(digitsOnly(e.target.value))} />
        </Field>
      </div>
      <Field label="Name on card (optional)" id="name">
        <input id="name" autoComplete="cc-name" placeholder="As shown on card"
          value={name} onChange={(e) => setName(e.target.value)} />
      </Field>
      <ConsentBox id="card-agree" checked={consent} onChange={setConsent} error={errors.privacy_consent}>
        I agree that SecurePay uses my details to process and protect this payment, as the privacy notice says.
      </ConsentBox>
      <button className="btn primary with-lock" type="submit" disabled={busy}>
        <span className="pay-label"><LockIcon /> {busy ? "Processing…" : `Pay ${money(session.amount, session.currency)}`}</span>
        {busy && <span className="pay-meter" aria-hidden="true"><b /><b /><b /></span>}
      </button>
      <a className="cancel-link" href={session.return_url}>
        Cancel and return to {session.merchant.name}
      </a>
      <p className="muted tiny">
        {/* Updates every second, so it is not a live region; the page reloads the result when it ends. */}
        Session expires in {countdown(session.expires_at, now)} · Card details are encrypted and never shared with the shop.
      </p>
    </form>
    </div>
  );
}
