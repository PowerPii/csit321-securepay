import { FormEvent, useCallback, useEffect, useState } from "react";
import { Account, bank, BankError, Card, Dispute, DisputeReason, Message, Transaction } from "./api";
import { IceCubes, Wordmark } from "./Brand";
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
  dispute_credit: "Dispute credit",
  dispute_reversal: "Dispute closed for the shop",
};

const REASON_TEXT: Record<DisputeReason, string> = {
  fraudulent: "I didn't make this payment",
  product_not_received: "I paid but never got it",
  product_unacceptable: "It wasn't as described, or it was faulty",
};

const DISPUTE_STATUS: Record<Dispute["status"], string> = {
  open: "We gave you the money back and asked the shop to answer.",
  shop_answered: "The shop answered. Read it and tell us who is right.",
  resolved_for_you: "Closed: you keep the money.",
  resolved_for_shop: "Closed: the money went back to the shop.",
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
  const [disputing, setDisputing] = useState<Transaction | null>(null);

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

      <Disputes disputes={account.disputes ?? []} onDone={onChange} onError={handle} />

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
        {disputing && (
          <DisputeForm
            payment={disputing}
            onCancel={() => setDisputing(null)}
            onDone={(a) => {
              setDisputing(null);
              onChange(a);
            }}
            onError={handle}
          />
        )}
        <Statement transactions={account.transactions} onDispute={setDisputing} />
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
        <span className="card-bank">
          <Wordmark />
        </span>
        <IceCubes />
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

function Statement({
  transactions,
  onDispute,
}: {
  transactions: Transaction[];
  onDispute: (t: Transaction) => void;
}) {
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
                {t.disputable && (
                  <button
                    type="button"
                    className="link tiny"
                    onClick={() => onDispute(t)}
                    aria-label={`Dispute the payment to ${t.description}, ${signed(t.amount)}`}
                  >
                    Dispute
                  </button>
                )}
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
      <p className="muted tiny">Text messages from Kopi Bank. There is no real phone in the sandbox, so they arrive here.</p>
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

/** v2 chargebacks: tell the bank what went wrong with a posted card payment. The bank gives
 * the money back at once and asks the shop's bank to answer. */
function DisputeForm({
  payment,
  onCancel,
  onDone,
  onError,
}: {
  payment: Transaction;
  onCancel: () => void;
  onDone: (a: Account) => void;
  onError: (e: unknown) => void;
}) {
  const [reason, setReason] = useState<DisputeReason | null>(null);
  const [details, setDetails] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function send(e: FormEvent) {
    e.preventDefault();
    if (!reason) {
      setError("Choose what went wrong.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      onDone(await bank.dispute(payment.reference, reason, details.trim()));
    } catch (err) {
      if (err instanceof BankError && err.status !== 401) setError(err.message);
      else onError(err);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="form dispute-form box" onSubmit={send} noValidate aria-labelledby="dispute-title">
      <h3 id="dispute-title">
        Dispute {signed(payment.amount)} at {payment.description}
      </h3>
      <fieldset className={error ? "field has-error" : "field"}>
        <legend>What went wrong?</legend>
        {(Object.keys(REASON_TEXT) as DisputeReason[]).map((r) => (
          <label key={r} className="choice">
            <input
              type="radio"
              name="dispute-reason"
              value={r}
              checked={reason === r}
              onChange={() => setReason(r)}
              disabled={r === "fraudulent" && payment.approved_with_code}
            />
            {REASON_TEXT[r]}
            {r === "fraudulent" && payment.approved_with_code && (
              <span className="muted tiny block">Not possible: this payment was approved with the code we texted you.</span>
            )}
          </label>
        ))}
        {error && (
          <span className="error" role="alert">
            {error}
          </span>
        )}
      </fieldset>
      <div className="field">
        <label htmlFor="dispute-details">Tell us more (optional)</label>
        <textarea
          id="dispute-details"
          rows={3}
          maxLength={500}
          value={details}
          onChange={(e) => setDetails(e.target.value)}
        />
      </div>
      <p className="muted tiny">
        We'll give you the money back now and ask the shop to answer. If the shop shows the payment was right, we'll
        ask you before taking it back.
      </p>
      <div className="pair">
        <button type="button" className="btn" onClick={onCancel}>
          Cancel
        </button>
        <button type="submit" className="btn primary" disabled={busy}>
          Dispute payment
        </button>
      </div>
    </form>
  );
}

/** v2 chargebacks: the holder's disputes. When the shop has answered, the holder decides. */
function Disputes({
  disputes,
  onDone,
  onError,
}: {
  disputes: Dispute[];
  onDone: (a: Account) => void;
  onError: (e: unknown) => void;
}) {
  const [busy, setBusy] = useState(false);
  if (disputes.length === 0) return null;

  async function decide(d: Dispute, decision: "shop_is_right" | "keep_dispute") {
    setBusy(true);
    try {
      onDone(await bank.decide(d.case_id, decision));
    } catch (e) {
      onError(e);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="box disputes" aria-labelledby="disputes-title">
      <h2 id="disputes-title">Disputes</h2>
      <ul className="cases">
        {disputes.map((d) => (
          <li key={d.case_id} className={d.status === "shop_answered" ? "case live" : "case"}>
            <span className="text-head">
              <strong>
                {d.shop} · {sgd(d.amount)}
              </strong>
              <span className="muted tiny">Case {d.case_id}</span>
            </span>
            <span className="muted small">{REASON_TEXT[d.reason]}</span>
            <span>{DISPUTE_STATUS[d.status]}</span>
            {d.status === "shop_answered" && (
              <>
                <blockquote className="answer">{d.shop_answer}</blockquote>
                <div className="pair">
                  <button type="button" className="btn" disabled={busy} onClick={() => decide(d, "shop_is_right")}>
                    The shop is right
                  </button>
                  <button type="button" className="btn primary" disabled={busy} onClick={() => decide(d, "keep_dispute")}>
                    Keep my dispute
                  </button>
                </div>
                <span className="muted tiny">If the shop is right, the {sgd(d.amount)} we gave back goes to the shop again.</span>
              </>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}
