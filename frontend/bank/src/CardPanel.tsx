import { FormEvent, useEffect, useState } from "react";
import { bank, BankError, Card } from "./api";
import { Wordmark } from "./Brand";
import Copy from "./Copy";
import { expiry, grouped } from "./format";
import { Icon } from "./icons";

/** How long the full card number stays on screen after the password, in seconds. */
export const SHOW_SECONDS = 60;

/** The card face: dark roast, a kopitiam cup seen from above sitting off the edge, the chip
 * and the Visa mark. Real text, so the number reads out once it is shown. */
function Face({ card, name, shown }: { card: Card; name: string; shown: Card | null }) {
  return (
    <div className="card-face">
      <svg className="card-cup" viewBox="0 0 200 200" aria-hidden="true" focusable="false">
        <circle cx="100" cy="100" r="96" fill="none" stroke="#BFDDEC" strokeWidth="10" opacity=".9" />
        <circle cx="100" cy="100" r="78" fill="#5A3A26" />
        <path
          d="M62 92c10-22 44-30 62-12 12 12 4 30-12 30-14 0-16-14-6-16"
          fill="none"
          stroke="#EADBC8"
          strokeWidth="7"
          strokeLinecap="round"
          opacity=".55"
        />
      </svg>
      <span className="card-top">
        <Wordmark />
        <span className="card-kind">Debit</span>
      </span>
      <svg className="card-chip" viewBox="0 0 40 30" aria-hidden="true" focusable="false">
        <rect x="1" y="1" width="38" height="28" rx="6" fill="#D9C7A6" />
        <path d="M14 1v28M26 1v28M1 11h13M26 11h13M1 19h13M26 19h13" stroke="#A88C62" strokeWidth="1.4" fill="none" />
      </svg>
      <span className="card-number">
        {shown?.number ? grouped(shown.number) : `•••• •••• •••• ${card.last4}`}
      </span>
      <span className="card-row">
        <span className="card-name">{name.toUpperCase()}</span>
        <span className="card-exp">
          <span className="card-exp-label" aria-hidden="true">
            VALID
            <br />
            THRU
          </span>
          <span>{expiry(card.expiry_month, card.expiry_year)}</span>
        </span>
        <span className="card-visa">VISA</span>
      </span>
    </div>
  );
}

/** The debit card: its face, then the full number, expiry and security code after the
 * password again. They hide again after a minute, or at once with Hide. */
export default function CardPanel({
  card,
  name,
  onError,
}: {
  card: Card;
  name: string;
  onError: (e: unknown) => void;
}) {
  const [shown, setShown] = useState<Card | null>(null);
  const [left, setLeft] = useState(SHOW_SECONDS);
  const [asking, setAsking] = useState(false);
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!shown) return;
    setLeft(SHOW_SECONDS);
    const t = window.setInterval(() => setLeft((s) => s - 1), 1000);
    return () => window.clearInterval(t);
  }, [shown]);

  useEffect(() => {
    if (left <= 0) setShown(null);
  }, [left]);

  async function reveal(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      setShown(await bank.revealCard(password));
      setAsking(false);
      setPassword("");
    } catch (err) {
      if (err instanceof BankError && err.code === "wrong_password") setError("That password is not right.");
      else if (err instanceof BankError && err.status !== 401) setError(err.message);
      else onError(err);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="box card-panel" aria-labelledby="card-title">
      <div className="section-head">
        <h2 id="card-title">Your debit card</h2>
        <span className="muted tiny">Visa debit · ends {card.last4}</span>
      </div>
      <Face card={card} name={name} shown={shown} />
      {shown?.number ? (
        <>
          <dl className="details">
            <div>
              <dt>Card number</dt>
              <dd>
                <span className="mono">{grouped(shown.number)}</span>
                <Copy value={shown.number} label="card number" />
              </dd>
            </div>
            <div>
              <dt>Expiry</dt>
              <dd>
                <span className="mono">{expiry(card.expiry_month, card.expiry_year)}</span>
                <Copy value={expiry(card.expiry_month, card.expiry_year)} label="expiry" />
              </dd>
            </div>
            <div>
              <dt>Security code</dt>
              <dd>
                <span className="mono">CVC {shown.cvc}</span>
                <Copy value={shown.cvc ?? ""} label="security code" />
              </dd>
            </div>
          </dl>
          <div className="row-between">
            <span className="muted tiny" aria-live="off">
              Hides in {left} s
            </span>
            <button type="button" className="btn" onClick={() => setShown(null)}>
              Hide card details
            </button>
          </div>
        </>
      ) : asking ? (
        <form className="form reveal" onSubmit={reveal} noValidate>
          <div className={error ? "field has-error" : "field"}>
            <label htmlFor="reveal-password">Enter your password to see the card number</label>
            <input
              id="reveal-password"
              type="password"
              autoComplete="current-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              aria-invalid={error ? true : undefined}
              aria-describedby={error ? "reveal-error" : undefined}
              autoFocus
            />
            {error && (
              <span className="error" id="reveal-error">
                {error}
              </span>
            )}
          </div>
          <div className="pair">
            <button type="button" className="btn" onClick={() => setAsking(false)}>
              Cancel
            </button>
            <button type="submit" className="btn primary" disabled={busy}>
              Show
            </button>
          </div>
        </form>
      ) : (
        <button type="button" className="btn with-icon" onClick={() => setAsking(true)}>
          <Icon name="eye" />
          Show card details
        </button>
      )}
      <p className="muted tiny">
        <Icon name="shield" className="icon inline" /> Works only at SecurePay checkouts. Some payments ask for a code
        we text to Messages.
      </p>
    </section>
  );
}
