import { FormEvent, useCallback, useEffect, useState } from "react";
import { Account, bank, BankError, Card, Message, Transaction } from "./api";
import { expiry, grouped, sgd, signed, when } from "./format";

const REFRESH_MS = 10_000;
const TOP_UPS = [10_000, 50_000, 100_000];

const STATUS_TEXT: Record<Transaction["status"], string> = {
  pending: "On hold",
  posted: "Posted",
  cancelled: "Released",
};

const KIND_TEXT: Record<Transaction["kind"], string> = {
  deposit: "Deposit",
  card_payment: "Card payment",
  card_refund: "Card refund",
  payout: "Payout",
};

type Props = {
  account: Account;
  onChange: (a: Account) => void;
  onSignedOut: () => void;
};

/** The signed-in account: balances, the debit card and the statement. The statement
 * refreshes every 10 seconds while the page is open, so a payment shows up on its own. */
export default function Banking({ account, onChange, onSignedOut }: Props) {
  const [problem, setProblem] = useState<string | null>(null);

  const handle = useCallback(
    (e: unknown) => {
      if (e instanceof BankError && e.status === 401) onSignedOut();
      else setProblem(e instanceof BankError ? e.message : "Something went wrong.");
    },
    [onSignedOut],
  );

  const refresh = useCallback(() => {
    bank
      .account()
      .then((a) => {
        setProblem(null);
        onChange(a);
      })
      .catch(handle);
  }, [onChange, handle]);

  useEffect(() => {
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible") refresh();
    }, REFRESH_MS);
    return () => window.clearInterval(timer);
  }, [refresh]);

  return (
    <div className="banking">
      <h1>Hello, {account.name.split(" ")[0]}</h1>
      <p className="muted small">
        Everyday account {account.account_number} · {account.email}
      </p>
      {problem && (
        <p className="alert" role="alert">
          {problem}
        </p>
      )}

      <Messages messages={account.messages} />

      <section className="balances" aria-label="Balances">
        <div className="box stat main">
          <span className="label">Available to spend</span>
          <span className="big">{sgd(account.available)}</span>
        </div>
        <div className="box stat">
          <span className="label">Balance</span>
          <span className="mid">{sgd(account.balance)}</span>
        </div>
        <div className="box stat">
          <span className="label">On hold for card payments</span>
          <span className="mid">{sgd(account.pending)}</span>
        </div>
      </section>

      <div className="columns">
        <DebitCard card={account.card} name={account.name} onError={handle} />
        <TopUp onDone={onChange} onError={handle} />
      </div>

      <section className="box" aria-labelledby="statement-title">
        <div className="section-head">
          <h2 id="statement-title">Statement</h2>
          <button type="button" className="link" onClick={refresh}>
            Refresh
          </button>
        </div>
        <Statement transactions={account.transactions} />
      </section>
    </div>
  );
}

function DebitCard({ card, name, onError }: { card: Card; name: string; onError: (e: unknown) => void }) {
  const [shown, setShown] = useState<Card | null>(null);
  const [asking, setAsking] = useState(false);
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);

  async function reveal(e: FormEvent) {
    e.preventDefault();
    setError(null);
    try {
      setShown(await bank.revealCard(password));
      setAsking(false);
      setPassword("");
    } catch (err) {
      if (err instanceof BankError && err.status !== 401) setError(err.message);
      else if (err instanceof BankError && err.code === "wrong_password") setError("That password is not right.");
      else onError(err);
    }
  }

  return (
    <section className="box" aria-labelledby="card-title">
      <h2 id="card-title">Your debit card</h2>
      <div className="card-face" aria-label="Visa debit card">
        <span className="card-bank">SecurePay Bank</span>
        <span className="card-number">{shown?.number ? grouped(shown.number) : `•••• •••• •••• ${card.last4}`}</span>
        <span className="card-row">
          <span>{name.toUpperCase()}</span>
          <span>
            {expiry(card.expiry_month, card.expiry_year)}
            {shown?.cvc && <span className="cvc"> · CVC {shown.cvc}</span>}
          </span>
        </span>
        <span className="card-brand">VISA Debit</span>
      </div>
      {shown ? (
        <button type="button" className="btn" onClick={() => setShown(null)}>
          Hide card details
        </button>
      ) : asking ? (
        <form className="form" onSubmit={reveal} noValidate>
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
            <button type="submit" className="btn primary">
              Show
            </button>
          </div>
        </form>
      ) : (
        <button type="button" className="btn" onClick={() => setAsking(true)}>
          Show card details
        </button>
      )}
      <p className="muted tiny">Pay with this card at a SecurePay checkout. Use the expiry and CVC shown here.</p>
    </section>
  );
}

function TopUp({ onDone, onError }: { onDone: (a: Account) => void; onError: (e: unknown) => void }) {
  const [busy, setBusy] = useState(false);

  async function add(amount: number) {
    setBusy(true);
    try {
      onDone(await bank.topUp(amount));
    } catch (e) {
      onError(e);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="box" aria-labelledby="topup-title">
      <h2 id="topup-title">Add sandbox money</h2>
      <p className="muted small">Pretend money, for trying payments. Balances stop at S$10,000.</p>
      <div className="topups">
        {TOP_UPS.map((amount) => (
          <button key={amount} type="button" className="btn" disabled={busy} onClick={() => add(amount)}>
            + {sgd(amount)}
          </button>
        ))}
      </div>
    </section>
  );
}

function Statement({ transactions }: { transactions: Transaction[] }) {
  if (transactions.length === 0) return <p className="muted">No transactions yet.</p>;
  return (
    <div className="table-wrap">
      <table>
        <caption className="sr-only">Latest transactions, newest first</caption>
        <thead>
          <tr>
            <th scope="col">Date</th>
            <th scope="col">Description</th>
            <th scope="col">Status</th>
            <th scope="col" className="num">
              Amount
            </th>
            <th scope="col" className="num">
              Balance
            </th>
          </tr>
        </thead>
        <tbody>
          {transactions.map((t) => (
            <tr key={t.reference} className={t.status}>
              <td className="nowrap">{when(t.created_at)}</td>
              <td>
                {t.description}
                <span className="muted tiny block">
                  <span className="phone-only">{when(t.created_at)} · </span>
                  {KIND_TEXT[t.kind]} · {t.reference}
                </span>
              </td>
              <td>
                <span className={`status ${t.status}`}>{STATUS_TEXT[t.status]}</span>
              </td>
              <td className={t.amount < 0 ? "num" : "num in"}>{signed(t.amount)}</td>
              <td className="num">{t.balance_after === null ? "" : sgd(t.balance_after)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

const MESSAGE_STATUS: Record<Message["status"], string> = {
  pending: "Waiting for this code",
  authenticated: "Code used: payment approved",
  failed: "Too many wrong codes",
  expired: "Expired",
};

/** The bank's text messages, as a phone would show them: 3-D Secure codes for card payments
 * at a SecurePay checkout. A code still waiting to be used comes first and stands out. */
function Messages({ messages }: { messages: Message[] }) {
  if (messages.length === 0) return null;
  return (
    <section className="box messages" aria-labelledby="messages-title">
      <h2 id="messages-title">Messages</h2>
      <p className="muted tiny">Text messages from SecurePay Bank. There is no real phone in the sandbox, so they arrive here.</p>
      <ul className="texts">
        {messages.slice(0, 5).map((m) => (
          <li key={m.three_ds_id} className={m.status === "pending" ? "text live" : "text"}>
            <span className="text-head">
              <strong>{m.from}</strong>
              <span className="muted tiny">{when(m.sent_at)}</span>
            </span>
            <span>{m.text}</span>
            {m.status === "pending" ? (
              <span className="code" aria-label={`Code ${m.code.split("").join(" ")}`}>
                {m.code}
              </span>
            ) : null}
            <span className="muted tiny">{MESSAGE_STATUS[m.status]}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}
