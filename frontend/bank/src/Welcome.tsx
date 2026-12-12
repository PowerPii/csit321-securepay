import { FormEvent, useState } from "react";
import { Account, bank, BankError } from "./api";
import { Glass } from "./Brand";

type Mode = "sign-in" | "sign-up";

/** Sign in, or open a personal account (S$1,000 of sandbox money and a debit card). */
export default function Welcome({ onSignedIn }: { onSignedIn: (a: Account) => void }) {
  const [mode, setMode] = useState<Mode>("sign-in");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<BankError | null>(null);
  const [busy, setBusy] = useState(false);

  function switchTo(next: Mode) {
    setMode(next);
    setError(null);
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      onSignedIn(mode === "sign-in" ? await bank.signIn(email, password) : await bank.signUp(name, email, password));
    } catch (err) {
      setError(err instanceof BankError ? err : new BankError(0, "unknown", "Something went wrong."));
      setBusy(false);
    }
  }

  const fieldError = (param: string) =>
    error?.param === param ? (
      <span className="error" id={`${param}-error`}>
        {error.message}
      </span>
    ) : null;

  return (
    <div className="welcome">
      <section className="intro">
        <div className="intro-head">
          <Glass />
          <h1>Banking for trying SecurePay</h1>
        </div>
        <p>
          Kopi Bank is a pretend bank. Open an account, pay with its card at any SecurePay checkout, then come
          back and watch the money move.
        </p>
        <ol className="order" aria-label="How it works">
          <li>
            <b>Open</b>
            <span>
              Get <strong>S$1,000 of sandbox money</strong> and a Visa debit card.
            </span>
          </li>
          <li>
            <b>Pay</b>
            <span>Use the card at a SecurePay checkout, like Volt &amp; Co.</span>
          </li>
          <li>
            <b>Watch</b>
            <span>On hold while the shop has only authorised it, taken at capture, back if the shop refunds you.</span>
          </li>
        </ol>
        <p className="muted small">Nothing here is real money. Please do not use a password you use anywhere else.</p>
      </section>

      <section className="box auth" aria-labelledby="auth-title">
        <div className="tabs" role="tablist" aria-label="Sign in or open an account">
          <button
            type="button"
            role="tab"
            aria-selected={mode === "sign-in"}
            className={mode === "sign-in" ? "tab on" : "tab"}
            onClick={() => switchTo("sign-in")}
          >
            Sign in
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={mode === "sign-up"}
            className={mode === "sign-up" ? "tab on" : "tab"}
            onClick={() => switchTo("sign-up")}
          >
            Open an account
          </button>
        </div>
        <form className="form" onSubmit={submit} noValidate>
          <h2 id="auth-title">{mode === "sign-in" ? "Sign in to online banking" : "Open a personal account"}</h2>
          {mode === "sign-up" && (
            <div className={error?.param === "name" ? "field has-error" : "field"}>
              <label htmlFor="name">Your name</label>
              <input
                id="name"
                autoComplete="name"
                value={name}
                onChange={(e) => setName(e.target.value)}
                aria-invalid={error?.param === "name" || undefined}
                aria-describedby={error?.param === "name" ? "name-error" : undefined}
                required
              />
              {fieldError("name")}
            </div>
          )}
          <div className={error?.param === "email" ? "field has-error" : "field"}>
            <label htmlFor="email">Email</label>
            <input
              id="email"
              type="email"
              autoComplete={mode === "sign-in" ? "username" : "email"}
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              aria-invalid={error?.param === "email" || undefined}
              aria-describedby={error?.param === "email" ? "email-error" : undefined}
              required
            />
            {fieldError("email")}
          </div>
          <div className={error?.param === "password" ? "field has-error" : "field"}>
            <label htmlFor="password">Password</label>
            <input
              id="password"
              type="password"
              autoComplete={mode === "sign-in" ? "current-password" : "new-password"}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              aria-invalid={error?.param === "password" || undefined}
              aria-describedby={
                error?.param === "password" ? "password-error" : mode === "sign-up" ? "password-hint" : undefined
              }
              required
            />
            {mode === "sign-up" && error?.param !== "password" && (
              <span className="muted tiny" id="password-hint">
                At least 12 characters.
              </span>
            )}
            {fieldError("password")}
          </div>
          {error && !error.param && (
            <p className="alert" role="alert">
              {error.message}
            </p>
          )}
          <button className="btn primary" type="submit" disabled={busy}>
            {busy ? "Please wait…" : mode === "sign-in" ? "Sign in" : "Open my account"}
          </button>
        </form>
      </section>
    </div>
  );
}
