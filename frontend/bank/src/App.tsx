import { useEffect, useState } from "react";
import { Account, bank, BankError } from "./api";
import Banking from "./Banking";
import ProveAge, { parseRequest } from "./ProveAge";
import Welcome from "./Welcome";

/** SecurePay Bank: a pretend bank for trying SecurePay (docs/v2/BANK.md). Signed out, it
 * offers sign-in and a new account; signed in, the account, its card and statement. */
export default function App() {
  const [account, setAccount] = useState<Account | null>(null);
  const [checking, setChecking] = useState(true);
  // v2 ZK age proofs: a shop's checkout sent the shopper here to prove their age.
  const proving = window.location.pathname === "/prove-age";
  const [ageRequest] = useState(() => (proving ? parseRequest(window.location.hash) : null));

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
          <svg width="28" height="28" viewBox="0 0 64 64" aria-hidden="true">
            <rect width="64" height="64" rx="15" fill="currentColor" />
            <path d="M32 13 50 23v4H14v-4Z M18 30h5v15h-5z M29.5 30h5v15h-5z M41 30h5v15h-5z" fill="#F1F5F3" />
            <path d="M14 48h36v4H14z" fill="#D9B45A" />
          </svg>
          <span className="logo-name">SecurePay Bank</span>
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
        ) : account && proving ? (
          <ProveAge request={ageRequest} account={account} onChange={setAccount} />
        ) : account ? (
          <Banking account={account} onChange={setAccount} onSignedOut={() => setAccount(null)} />
        ) : (
          <Welcome onSignedIn={setAccount} />
        )}
      </main>
      <footer className="foot small muted">
        A sandbox bank for the SecurePay project. No real money moves and its cards work only at
        SecurePay checkouts.
      </footer>
    </>
  );
}
