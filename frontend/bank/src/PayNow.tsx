import { useEffect, useState } from "react";
import { Account, bank, BankError, PayNowRequest } from "./api";
import { sgd, when } from "./format";
import Welcome from "./Welcome";

/** The QR on a SecurePay checkout opens /paynow#pnr_... (docs/v2/PAYNOW.md). */
export function parseRequestId(hash: string): string | null {
  const id = hash.replace(/^#/, "");
  return /^pnr_[0-9A-Za-z]{24}$/.test(id) ? id : null;
}

/** Kopi Bank's "Pay by PayNow" page: a simulated PayNow QR, paid from this account at
 * once. The shop's checkout sees it within a few seconds. No real PayNow, no real money. */
export default function PayNow({
  requestId,
  account,
  onChange,
}: {
  requestId: string | null;
  account: Account | null;
  onChange: (a: Account | null) => void;
}) {
  const [request, setRequest] = useState<PayNowRequest | null>(null);
  const [missing, setMissing] = useState(!requestId);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [stillOpen, setStillOpen] = useState(false);

  useEffect(() => {
    if (!requestId) return;
    bank
      .paynowRequest(requestId)
      .then(setRequest)
      .catch(() => setMissing(true));
    // Again after signing in: "paid by you" depends on who is signed in.
  }, [requestId, account?.account_id]);

  if (missing || !requestId) {
    return (
      <section className="box">
        <h1>Pay by PayNow</h1>
        <p>This PayNow code is not valid. Go back to the shop's checkout and scan the code again.</p>
      </section>
    );
  }
  if (!request) {
    return (
      <p className="center muted" role="status">
        Loading…
      </p>
    );
  }

  async function pay() {
    if (!requestId) return;
    setBusy(true);
    setError(null);
    try {
      const answer = await bank.payNow(requestId);
      setRequest(answer.paynow);
      onChange(answer.account);
    } catch (err) {
      setError(err instanceof BankError ? err.message : "Something went wrong. Please try again.");
      bank.paynowRequest(requestId).then(setRequest).catch(() => undefined);
    } finally {
      setBusy(false);
    }
  }

  // The QR opened this page in a new tab: close it so the shop's checkout shows again. A
  // browser lets a page close only a tab a script opened, so if this one stays, say where to go.
  function backToShop() {
    window.close();
    window.setTimeout(() => {
      if (!window.closed) setStillOpen(true);
    }, 300);
  }

  const summary = (
    <dl className="paynow-summary">
      <div>
        <dt>To</dt>
        <dd>{request.shop}</dd>
      </div>
      <div>
        <dt>Amount</dt>
        <dd className="amount">{sgd(request.amount)}</dd>
      </div>
      <div>
        <dt>Reference</dt>
        <dd>{request.reference}</dd>
      </div>
    </dl>
  );

  let body;
  if (request.status === "paid") {
    body = request.paid_by_you ? (
      <>
        <p role="status">
          Paid{request.paid_at ? ` on ${when(request.paid_at)}` : ""}. You can go back to the shop's checkout: it shows
          the payment within a few seconds.
        </p>
        <button type="button" className="btn primary" onClick={backToShop}>
          Back to the shop
        </button>
        {stillOpen && (
          <p className="muted small" role="status">
            Switch back to the shop's checkout tab or app. It shows your payment within a few seconds.
          </p>
        )}
      </>
    ) : (
      <p role="status">This PayNow code has already been paid.</p>
    );
  } else if (request.status === "expired" || request.status === "cancelled") {
    body = (
      <p role="status">
        This PayNow code is no longer open, so nothing was paid. Go back to the shop's checkout to pay again.
      </p>
    );
  } else if (!account) {
    body = (
      <>
        <p>Sign in to your Kopi Bank account to pay this.</p>
        <Welcome onSignedIn={onChange} />
      </>
    );
  } else {
    body = (
      <>
        {error && (
          <p className="alert" role="alert">
            {error}
          </p>
        )}
        <p className="muted small">
          From your account ending {account.account_number.slice(-4)}. Available {sgd(account.available)}.
        </p>
        <button type="button" className="btn primary" onClick={pay} disabled={busy}>
          {busy ? "Paying…" : `Pay ${sgd(request.amount)}`}
        </button>
      </>
    );
  }

  return (
    <section className="box paynow" aria-labelledby="paynow-title">
      <h1 id="paynow-title">Pay by PayNow</h1>
      {summary}
      {body}
    </section>
  );
}
