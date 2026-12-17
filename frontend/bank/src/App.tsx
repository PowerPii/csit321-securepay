import { useEffect, useState } from "react";
import { Account, bank, BankError } from "./api";
import Banking from "./Banking";
import PayNow, { parseRequestId } from "./PayNow";
import ProveAge, { parseRequest } from "./ProveAge";
import Welcome from "./Welcome";
import { Wordmark } from "./Brand";

/** Kopi Bank: a pretend bank for trying SecurePay (docs/v2/BANK.md). Signed out, it
 * offers sign-in and a new account; signed in, the account, its card and statement. */
export default function App() {
  const [account, setAccount] = useState<Account | null>(null);
  const [checking, setChecking] = useState(true);
  // v2 ZK age proofs: a shop's checkout sent the shopper here to prove their age.
  const proving = window.location.pathname === "/prove-age";
  const [ageRequest] = useState(() => (proving ? parseRequest(window.location.hash) : null));
  // v2 simulated PayNow: a shop's checkout QR opens /paynow#pnr_... (docs/v2/PAYNOW.md).
  const payingNow = window.location.pathname === "/paynow";
  const [paynowId] = useState(() => (payingNow ? parseRequestId(window.location.hash) : null));

  useEffect(() => {
    bank
      .account()
      .then(setAccount)
      .catch((e) => {
        if (!(e instanceof BankError) || e.status !== 401) console.warn(e);
      })
      .finally(() => setChecking(false));
  }, []);

  return (
    <>
      <a className="skip" href="#main">
        Skip to content
      </a>
      <header className="top">
        <span className="logo">
          <Wordmark />
          <span className="pill" title="A pretend bank: no real money, no real cards">
            Sandbox
          </span>
        </span>
        {account && (
          <span className="who">
            <span className="muted small">{account.name}</span>
            <button
              type="button"
              className="link"
              onClick={() => bank.signOut().finally(() => setAccount(null))}
            >
              Sign out
            </button>
          </span>
        )}
      </header>
      <main id="main">
        {checking ? (
          <p className="center muted" role="status">
            Loading…
          </p>
        ) : payingNow ? (
          <PayNow requestId={paynowId} account={account} onChange={setAccount} />
        ) : account && proving ? (
          <ProveAge request={ageRequest} account={account} onChange={setAccount} />
        ) : account ? (
          <Banking account={account} onChange={setAccount} onSignedOut={() => setAccount(null)} />
        ) : (
          <Welcome onSignedIn={setAccount} />
        )}
      </main>
      <footer className="foot small muted">
        Kopi Bank is a sandbox bank for the SecurePay project. No real money moves and its cards work
        only at SecurePay checkouts.
      </footer>
    </>
  );
}
