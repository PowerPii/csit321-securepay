import { FormEvent, useState } from "react";
import { Account, bank, BankError } from "./api";
import Copy from "./Copy";

type Props = { account: Account; onDone: (a: Account) => void; onError: (e: unknown) => void };

/** How others pay this account: its account number, and its PayNow QR. A business account
 * receives PayNow by its UEN; a personal account links a mobile number first. */
export default function Receive({ account, onDone, onError }: Props) {
  const business = account.kind === "business";
  const paynow = account.paynow ?? null;
  const [mobile, setMobile] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function link(value: string | null) {
    setBusy(true);
    setError(null);
    try {
      onDone(await bank.setPayNowMobile(value));
      setMobile("");
    } catch (e) {
      if (e instanceof BankError && e.status !== 401) setError(e.message);
      else onError(e);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="box receive" aria-labelledby="receive-title">
      <h1 id="receive-title" className="h2">
        Receive
      </h1>
      <dl className="paynow-summary">
        <div>
          <dt>Account name</dt>
          <dd>{account.name}</dd>
        </div>
        <div>
          <dt>Account number</dt>
          <dd className="mono">
            {account.account_number} <Copy value={account.account_number} label="account number" />
          </dd>
        </div>
        {business && account.registration_number && (
          <div>
            <dt>UEN</dt>
            <dd className="mono">{account.registration_number}</dd>
          </div>
        )}
      </dl>
      {business && (
        <p className="muted small">
          To get your SecurePay payouts here, add this account number in your SecurePay dashboard. SecurePay checks
          it with Kopi Bank before it sends any money.
        </p>
      )}

      <h2 className="h3">PayNow</h2>
      {paynow ? (
        <div className="paynow-code">
          {paynow.qr_svg && (
            <img className="qr" src={paynow.qr_svg} alt={`PayNow QR code for ${account.name}`} width={220} height={220} />
          )}
          <p>
            Anyone can pay you by scanning this code, or by PayNow to your{" "}
            {paynow.proxy_type === "uen" ? "UEN" : "mobile number"} <strong className="mono">{paynow.proxy}</strong>.
          </p>
          {!business && (
            <button type="button" className="link" onClick={() => link(null)} disabled={busy}>
              Unlink this mobile number
            </button>
          )}
        </div>
      ) : (
        <form
          className="form"
          onSubmit={(e: FormEvent) => {
            e.preventDefault();
            link(mobile);
          }}
          noValidate
        >
          <p className="muted small">Link your mobile number to receive PayNow, and get a QR code others can scan.</p>
          <div className={error ? "field has-error" : "field"}>
            <label htmlFor="paynow-mobile">Mobile number</label>
            <input
              id="paynow-mobile"
              type="tel"
              autoComplete="tel-national"
              placeholder="9123 4567"
              value={mobile}
              onChange={(e) => setMobile(e.target.value)}
              aria-invalid={!!error || undefined}
              aria-describedby={error ? "paynow-mobile-error" : undefined}
            />
            {error && (
              <span className="error" id="paynow-mobile-error">
                {error}
              </span>
            )}
          </div>
          <button type="submit" className="btn primary" disabled={busy || !mobile.trim()}>
            {busy ? "Linking…" : "Link to PayNow"}
          </button>
        </form>
      )}
      {paynow && error && (
        <p className="alert" role="alert">
          {error}
        </p>
      )}
    </section>
  );
}
