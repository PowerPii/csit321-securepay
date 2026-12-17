import { FormEvent, useState } from "react";
import { Account, AccountKind, bank, BankError } from "./api";
import { Glass } from "./Brand";

type Mode = "sign-in" | "sign-up";

/** Sign in, or open an account: personal (S$1,000 welcome credit and a debit card) or
 * business (under the company's UEN, for receiving SecurePay payouts). */
export default function Welcome({ onSignedIn }: { onSignedIn: (a: Account) => void }) {
  const [mode, setMode] = useState<Mode>("sign-in");
  const [kind, setKind] = useState<AccountKind>("personal");
  const [name, setName] = useState("");
  const [uen, setUen] = useState("");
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
      onSignedIn(
        mode === "sign-in"
          ? await bank.signIn(email, password)
          : await bank.signUp({
              kind,
              name,
              email,
              password,
              ...(kind === "business" ? { registration_number: uen } : {}),
            }),
      );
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
          <h1>Everyday banking, made simple</h1>
        </div>
        <p>
          Open an account in minutes, pay with your Kopi Bank card at any SecurePay checkout, and see every
          payment as it happens.
        </p>
        <ol className="order" aria-label="How it works">
          <li>
            <b>Open</b>
            <span>
              Get a Visa debit card and <strong>S$1,000 welcome credit</strong>.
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
          <h2 id="auth-title">
            {mode === "sign-in"
              ? "Sign in to online banking"
              : kind === "business"
                ? "Open a business account"
                : "Open a personal account"}
          </h2>
          {mode === "sign-up" && (
            <fieldset className="kinds">
              <legend>Account type</legend>
              <label className={kind === "personal" ? "choice on" : "choice"}>
                <input
                  type="radio"
                  name="kind"
                  value="personal"
                  checked={kind === "personal"}
                  onChange={() => setKind("personal")}
                />
                <span>
                  <b>Personal</b>
                  <span className="tiny muted">For you. A debit card and S$1,000 welcome credit.</span>
                </span>
              </label>
              <label className={kind === "business" ? "choice on" : "choice"}>
                <input
                  type="radio"
                  name="kind"
                  value="business"
                  checked={kind === "business"}
                  onChange={() => setKind("business")}
                />
                <span>
                  <b>Business</b>
                  <span className="tiny muted">For a registered company. Receives your SecurePay payouts.</span>
                </span>
              </label>
            </fieldset>
          )}
          {mode === "sign-up" && (
            <div className={error?.param === "name" ? "field has-error" : "field"}>
              <label htmlFor="name">{kind === "business" ? "Registered business name" : "Your name"}</label>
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
          {mode === "sign-up" && kind === "business" && (
            <div className={error?.param === "registration_number" ? "field has-error" : "field"}>
              <label htmlFor="uen">UEN</label>
              <input
                id="uen"
                autoComplete="off"
                value={uen}
                onChange={(e) => setUen(e.target.value)}
                aria-invalid={error?.param === "registration_number" || undefined}
                aria-describedby={error?.param === "registration_number" ? "registration_number-error" : "uen-hint"}
                required
              />
              {error?.param !== "registration_number" && (
                <span className="muted tiny" id="uen-hint">
                  As on your ACRA business profile, for example 202612345K.
                </span>
              )}
              {fieldError("registration_number")}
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
