import { FormEvent, useCallback, useRef, useState } from "react";
import { Account, bank, BankError, Payee, Scanned } from "./api";
import { sgd } from "./format";
import { Camera, cameraAvailable, readQrFromFile } from "./Scanner";

type Props = { account: Account; onDone: (a: Account) => void; onError: (e: unknown) => void };
type Way = "scan" | "account";

/** "S$12.50", "12.5" or "12" to cents; null if it isn't an amount. */
export function toCents(text: string): number | null {
  const clean = text.replace(/^\s*S?\$?\s*/i, "").replace(/,/g, "").trim();
  if (!/^\d{1,7}(\.\d{1,2})?$/.test(clean)) return null;
  const [dollars, cents = ""] = clean.split(".");
  return Number(dollars) * 100 + Number(cents.padEnd(2, "0"));
}

/** Send money: Scan and Pay (a PayNow QR, or a mobile number or UEN), or a transfer to a
 * Kopi Bank account number. Every payment shows who it goes to before it is sent. */
export default function Pay({ account, onDone, onError }: Props) {
  const [way, setWay] = useState<Way>("scan");
  const [sent, setSent] = useState<string | null>(null);

  const done = (a: Account, what: string) => {
    setSent(what);
    onDone(a);
  };

  return (
    <section className="box pay" aria-labelledby="pay-title">
      <h1 id="pay-title" className="h2">
        Pay
      </h1>
      <div className="tabs" role="tablist" aria-label="How to pay">
        {(
          [
            ["scan", "Scan and Pay"],
            ["account", "To an account number"],
          ] as const
        ).map(([id, label]) => (
          <button
            key={id}
            type="button"
            role="tab"
            aria-selected={way === id}
            className={way === id ? "tab on" : "tab"}
            onClick={() => {
              setWay(id);
              setSent(null);
            }}
          >
            {label}
          </button>
        ))}
      </div>
      {sent && (
        <p className="notice" role="status">
          {sent}
        </p>
      )}
      <p className="muted small">
        From your account ending {account.account_number.slice(-4)}. Available {sgd(account.available)}
        {account.transfer_limit ? `, and you can send ${sgd(account.transfer_limit.left_today)} more today` : ""}.
      </p>
      {way === "scan" ? (
        <ScanAndPay key="scan" onDone={done} onError={onError} reset={() => setSent(null)} />
      ) : (
        <ToAccount key="account" onDone={done} onError={onError} reset={() => setSent(null)} />
      )}
    </section>
  );
}

type Step = { onDone: (a: Account, what: string) => void; onError: (e: unknown) => void; reset: () => void };

function fieldOf(e: unknown, param: string): string | null {
  return e instanceof BankError && e.param === param ? e.message : null;
}

function ScanAndPay({ onDone, onError, reset }: Step) {
  const [camera, setCamera] = useState(false);
  const [proxy, setProxy] = useState("");
  const [found, setFound] = useState<Scanned | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const file = useRef<HTMLInputElement>(null);

  const look = useCallback(
    async (what: { payload: string } | { proxy: string }) => {
      setBusy(true);
      setProblem(null);
      reset();
      try {
        setFound(await bank.scan(what));
      } catch (e) {
        if (e instanceof BankError && e.status !== 401) setProblem(e.message);
        else onError(e);
      } finally {
        setBusy(false);
      }
    },
    [onError, reset],
  );

  const onCode = useCallback(
    (payload: string) => {
      setCamera(false);
      look({ payload });
    },
    [look],
  );

  async function upload(files: FileList | null) {
    const picture = files?.[0];
    if (file.current) file.current.value = "";
    if (!picture) return;
    const payload = await readQrFromFile(picture);
    if (payload) look({ payload });
    else setProblem("No QR code was found in this picture. Try a clearer one.");
  }

  if (found) {
    return (
      <Confirm
        found={found}
        onBack={() => setFound(null)}
        onDone={(a, what) => {
          setFound(null);
          setProxy("");
          onDone(a, what);
        }}
        onError={onError}
      />
    );
  }

  return (
    <div className="scan">
      {problem && (
        <p className="alert" role="alert">
          {problem}
        </p>
      )}
      {camera ? (
        <Camera onFound={onCode} onClose={() => setCamera(false)} />
      ) : (
        <div className="scan-actions">
          {cameraAvailable() && (
            <button type="button" className="btn primary" onClick={() => setCamera(true)} disabled={busy}>
              Scan a QR code
            </button>
          )}
          <label className="btn upload">
            Upload a picture of the code
            <input
              ref={file}
              type="file"
              accept="image/*"
              className="sr-only"
              onChange={(e) => upload(e.target.files)}
              disabled={busy}
            />
          </label>
        </div>
      )}
      <form
        className="form inline-form"
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          look({ proxy });
        }}
        noValidate
      >
        <div className="field">
          <label htmlFor="proxy">Or pay a mobile number or UEN</label>
          <input
            id="proxy"
            inputMode="text"
            autoComplete="off"
            placeholder="9123 4567 or 202612345K"
            value={proxy}
            onChange={(e) => setProxy(e.target.value)}
          />
        </div>
        <button type="submit" className="btn" disabled={busy || !proxy.trim()}>
          {busy ? "Looking…" : "Continue"}
        </button>
      </form>
    </div>
  );
}

/** Who and how much, before anything is sent. */
function Confirm({
  found,
  onBack,
  onDone,
  onError,
}: {
  found: Scanned;
  onBack: () => void;
  onDone: (a: Account, what: string) => void;
  onError: (e: unknown) => void;
}) {
  const fixed = found.type === "checkout" ? found.paynow.amount : found.amount_editable ? null : found.amount;
  const [amount, setAmount] = useState(
    found.type === "payee" && found.amount !== null ? (found.amount / 100).toFixed(2) : "",
  );
  const [note, setNote] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const to = found.type === "checkout" ? found.paynow.shop : found.name;

  async function pay(e: FormEvent) {
    e.preventDefault();
    setError(null);
    const cents = fixed ?? toCents(amount);
    if (cents === null || cents <= 0) {
      setError(new BankError(400, "invalid_field", "Enter an amount, for example 12.50.", "amount"));
      return;
    }
    setBusy(true);
    try {
      if (found.type === "checkout") {
        const answer = await bank.payNow(found.request_id);
        onDone(answer.account, `Paid ${sgd(cents)} to ${to}. The shop's checkout shows it within a few seconds.`);
      } else {
        const answer = await bank.payCode(found.payload, fixed === null ? cents : null, note.trim());
        onDone(answer.account, `Sent ${sgd(cents)} to ${to} by PayNow.`);
      }
    } catch (err) {
      if (err instanceof BankError && err.status !== 401) setError(err);
      else onError(err);
    } finally {
      setBusy(false);
    }
  }

  const checkoutClosed = found.type === "checkout" && found.paynow.status !== "open";
  const amountError = fieldOf(error, "amount");
  const noteError = fieldOf(error, "note");
  const otherError = error instanceof BankError && !amountError && !noteError ? error.message : null;

  return (
    <form className="form confirm" onSubmit={pay} noValidate>
      <dl className="paynow-summary">
        <div>
          <dt>To</dt>
          <dd>{to}</dd>
        </div>
        {found.type === "checkout" && (
          <div>
            <dt>Reference</dt>
            <dd>{found.paynow.reference}</dd>
          </div>
        )}
        {found.type === "payee" && (
          <div>
            <dt>PayNow</dt>
            <dd>{found.proxy_type === "uen" ? "UEN" : "Mobile number"}</dd>
          </div>
        )}
        {fixed !== null && (
          <div>
            <dt>Amount</dt>
            <dd className="amount">{sgd(fixed)}</dd>
          </div>
        )}
      </dl>
      {checkoutClosed ? (
        <p role="status">This shop's PayNow code is no longer open. Go back to the checkout to pay again.</p>
      ) : (
        <>
          {fixed === null && (
            <div className={amountError ? "field has-error" : "field"}>
              <label htmlFor="pay-amount">Amount (S$)</label>
              <input
                id="pay-amount"
                inputMode="decimal"
                autoComplete="off"
                value={amount}
                onChange={(e) => setAmount(e.target.value)}
                aria-invalid={!!amountError || undefined}
                aria-describedby={amountError ? "pay-amount-error" : undefined}
              />
              {amountError && (
                <span className="error" id="pay-amount-error">
                  {amountError}
                </span>
              )}
            </div>
          )}
          {found.type === "payee" && <Note value={note} onChange={setNote} error={noteError} id="pay-note" />}
          {otherError && (
            <p className="alert" role="alert">
              {otherError}
            </p>
          )}
          <div className="row-actions">
            <button type="submit" className="btn primary" disabled={busy}>
              {busy ? "Paying…" : fixed !== null ? `Pay ${sgd(fixed)}` : "Pay"}
            </button>
            <button type="button" className="link" onClick={onBack} disabled={busy}>
              Back
            </button>
          </div>
        </>
      )}
    </form>
  );
}

function Note({
  value,
  onChange,
  error,
  id,
}: {
  value: string;
  onChange: (v: string) => void;
  error: string | null;
  id: string;
}) {
  return (
    <div className={error ? "field has-error" : "field"}>
      <label htmlFor={id}>Note (optional)</label>
      <input
        id={id}
        maxLength={60}
        autoComplete="off"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        aria-invalid={!!error || undefined}
        aria-describedby={error ? `${id}-error` : undefined}
      />
      {error && (
        <span className="error" id={`${id}-error`}>
          {error}
        </span>
      )}
    </div>
  );
}

function ToAccount({ onDone, onError, reset }: Step) {
  const [number, setNumber] = useState("");
  const [payee, setPayee] = useState<Payee | null>(null);
  const [amount, setAmount] = useState("");
  const [note, setNote] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  async function lookUp(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    reset();
    try {
      setPayee(await bank.lookUpPayee(number));
    } catch (err) {
      if (err instanceof BankError && err.status !== 401) setError(err);
      else onError(err);
    } finally {
      setBusy(false);
    }
  }

  async function send(e: FormEvent) {
    e.preventDefault();
    if (!payee) return;
    setError(null);
    const cents = toCents(amount);
    if (cents === null || cents <= 0) {
      setError(new BankError(400, "invalid_field", "Enter an amount, for example 12.50.", "amount"));
      return;
    }
    setBusy(true);
    try {
      const answer = await bank.transfer(payee.account_number, cents, note.trim());
      setPayee(null);
      setNumber("");
      setAmount("");
      setNote("");
      onDone(answer.account, `Sent ${sgd(cents)} to ${payee.name.replace(/\.$/, "")}.`);
    } catch (err) {
      if (err instanceof BankError && err.status !== 401) setError(err);
      else onError(err);
    } finally {
      setBusy(false);
    }
  }

  const numberError = fieldOf(error, "account_number");
  const amountError = fieldOf(error, "amount");
  const noteError = fieldOf(error, "note");
  const otherError =
    error instanceof BankError && !numberError && !amountError && !noteError ? error.message : null;

  if (!payee) {
    return (
      <form className="form" onSubmit={lookUp} noValidate>
        <div className={numberError ? "field has-error" : "field"}>
          <label htmlFor="to-account">Kopi Bank account number</label>
          <input
            id="to-account"
            inputMode="numeric"
            autoComplete="off"
            placeholder="123-45678-9"
            value={number}
            onChange={(e) => setNumber(e.target.value)}
            aria-invalid={!!numberError || undefined}
            aria-describedby={numberError ? "to-account-error" : undefined}
          />
          {numberError && (
            <span className="error" id="to-account-error">
              {numberError}
            </span>
          )}
        </div>
        {otherError && (
          <p className="alert" role="alert">
            {otherError}
          </p>
        )}
        <button type="submit" className="btn primary" disabled={busy || !number.trim()}>
          {busy ? "Looking…" : "Continue"}
        </button>
      </form>
    );
  }

  return (
    <form className="form confirm" onSubmit={send} noValidate>
      <dl className="paynow-summary">
        <div>
          <dt>To</dt>
          <dd>{payee.name}</dd>
        </div>
        <div>
          <dt>Account</dt>
          <dd className="mono">
            {payee.account_number} · {payee.kind === "business" ? "Business" : "Personal"}
          </dd>
        </div>
      </dl>
      <div className={amountError ? "field has-error" : "field"}>
        <label htmlFor="send-amount">Amount (S$)</label>
        <input
          id="send-amount"
          inputMode="decimal"
          autoComplete="off"
          value={amount}
          onChange={(e) => setAmount(e.target.value)}
          aria-invalid={!!amountError || undefined}
          aria-describedby={amountError ? "send-amount-error" : undefined}
        />
        {amountError && (
          <span className="error" id="send-amount-error">
            {amountError}
          </span>
        )}
      </div>
      <Note value={note} onChange={setNote} error={noteError} id="send-note" />
      {otherError && (
        <p className="alert" role="alert">
          {otherError}
        </p>
      )}
      <div className="row-actions">
        <button type="submit" className="btn primary" disabled={busy}>
          {busy ? "Sending…" : `Send to ${payee.name}`}
        </button>
        <button type="button" className="link" onClick={() => setPayee(null)} disabled={busy}>
          Back
        </button>
      </div>
    </form>
  );
}
