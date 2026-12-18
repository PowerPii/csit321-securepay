import { FormEvent, useState } from "react";
import { Account, bank, BankError, DisputeReason, Transaction } from "./api";
import { day, dayHeading, sgd, signed, time, when } from "./format";
import { Icon, IconName } from "./icons";

export const STATUS_TEXT: Record<Transaction["status"], string> = {
  pending: "On hold",
  posted: "Posted",
  cancelled: "Released",
};

export const KIND_TEXT: Record<Transaction["kind"], string> = {
  deposit: "Deposit",
  card_payment: "Card payment",
  card_refund: "Card refund",
  payout: "Payout",
  dispute_credit: "Dispute credit",
  dispute_reversal: "Dispute closed for the shop",
  paynow_payment: "PayNow",
  paynow_refund: "PayNow refund",
  transfer_out: "Transfer",
  transfer_in: "Transfer in",
  paynow_out: "PayNow",
  paynow_in: "PayNow in",
};

export const REASON_TEXT: Record<DisputeReason, string> = {
  fraudulent: "I didn't make this payment",
  product_not_received: "I paid but never got it",
  product_unacceptable: "It wasn't as described, or it was faulty",
};

const KIND_ICON: Record<Transaction["kind"], IconName | null> = {
  deposit: "arrow-in",
  card_payment: null, // the shop's first letter instead
  card_refund: "refund",
  payout: "arrow-in",
  dispute_credit: "scale",
  dispute_reversal: "scale",
  paynow_payment: null, // the shop's first letter instead, as for a card payment
  paynow_refund: "refund",
  transfer_out: "arrow-out",
  transfer_in: "arrow-in",
  paynow_out: "arrow-out",
  paynow_in: "arrow-in",
};

export type Filter = "all" | "pending" | "in" | "out";

const FILTERS: { id: Filter; label: string }[] = [
  { id: "all", label: "All" },
  { id: "pending", label: "On hold" },
  { id: "in", label: "Money in" },
  { id: "out", label: "Money out" },
];

function keep(t: Transaction, f: Filter) {
  if (f === "pending") return t.status === "pending";
  if (f === "in") return t.amount > 0;
  if (f === "out") return t.amount < 0;
  return true;
}

type ListProps = {
  transactions: Transaction[];
  onChange: (a: Account) => void;
  onError: (e: unknown) => void;
  /** Show only the newest few (the overview). */
  limit?: number;
  /** Show the filter buttons (the Activity section). */
  filters?: boolean;
  /** The day headings' level: 3 inside a box with its own heading, 2 on the Activity page. */
  level?: 2 | 3;
};

/** The statement as a list grouped by day, newest first. Each line opens into a receipt,
 * which is where a posted card payment can be disputed. */
export default function ActivityList({ transactions, onChange, onError, limit, filters, level = 3 }: ListProps) {
  const DayHead = level === 2 ? "h2" : "h3";
  const [filter, setFilter] = useState<Filter>("all");
  const [open, setOpen] = useState<string | null>(null);

  const kept = transactions.filter((t) => keep(t, filter));
  const rows = limit ? kept.slice(0, limit) : kept;
  const groups: { key: string; heading: string; items: Transaction[] }[] = [];
  for (const t of rows) {
    const key = day(t.created_at);
    const last = groups[groups.length - 1];
    if (last?.key === key) last.items.push(t);
    else groups.push({ key, heading: dayHeading(t.created_at), items: [t] });
  }

  return (
    <>
      {filters && (
        <div className="filters" role="group" aria-label="Show">
          {FILTERS.map((f) => (
            <button
              key={f.id}
              type="button"
              className={filter === f.id ? "chip on" : "chip"}
              aria-pressed={filter === f.id}
              onClick={() => setFilter(f.id)}
            >
              {f.label}
              {f.id === "pending" && transactions.some((t) => t.status === "pending") && (
                <span className="chip-count">{transactions.filter((t) => t.status === "pending").length}</span>
              )}
            </button>
          ))}
        </div>
      )}
      {rows.length === 0 ? (
        <p className="empty">
          {transactions.length === 0
            ? "No transactions yet. Pay with your card at a SecurePay checkout and it shows up here."
            : "Nothing here with this filter."}
        </p>
      ) : (
        <div className="days">
          {groups.map((g) => (
            <section key={g.key} className="day" aria-label={g.heading}>
              <DayHead className="day-head">{g.heading}</DayHead>
              <ul className="lines">
                {g.items.map((t) => (
                  <Line
                    key={t.reference}
                    t={t}
                    open={open === t.reference}
                    onToggle={() => setOpen(open === t.reference ? null : t.reference)}
                    onChange={onChange}
                    onError={onError}
                  />
                ))}
              </ul>
            </section>
          ))}
        </div>
      )}
    </>
  );
}

function Line({
  t,
  open,
  onToggle,
  onChange,
  onError,
}: {
  t: Transaction;
  open: boolean;
  onToggle: () => void;
  onChange: (a: Account) => void;
  onError: (e: unknown) => void;
}) {
  const icon = KIND_ICON[t.kind];
  const id = `receipt-${t.reference}`;
  return (
    <li className={`line ${t.status}${open ? " open" : ""}`}>
      <button type="button" className="line-main" aria-expanded={open} aria-controls={id} onClick={onToggle}>
        <span className={`tile ${t.kind}`} aria-hidden="true">
          {icon ? <Icon name={icon} /> : (t.description.trim()[0] ?? "?").toUpperCase()}
        </span>
        <span className="line-text">
          <span className="line-title">{t.description}</span>
          <span className="muted tiny">
            {KIND_TEXT[t.kind]} · {time(t.created_at)}
          </span>
        </span>
        <span className="line-amount">
          <span className={t.amount < 0 ? "amount" : "amount in"}>{signed(t.amount)}</span>
          {t.status !== "posted" ? (
            <span className={`status ${t.status}`}>{STATUS_TEXT[t.status]}</span>
          ) : t.balance_after !== null ? (
            <span className="muted tiny">{sgd(t.balance_after)}</span>
          ) : null}
        </span>
        <Icon name="chevron" className="icon chevron" />
      </button>
      {open && <Receipt id={id} t={t} onChange={onChange} onError={onError} />}
    </li>
  );
}

/** One line of the statement in full, set like a kopitiam order slip: what happened to the
 * money, step by step, and the bank's reference. */
function Receipt({
  id,
  t,
  onChange,
  onError,
}: {
  id: string;
  t: Transaction;
  onChange: (a: Account) => void;
  onError: (e: unknown) => void;
}) {
  const [disputing, setDisputing] = useState(false);
  const card = t.kind === "card_payment";
  const steps: { label: string; at: string | null; state: "done" | "now" | "off" }[] = card
    ? [
        { label: `${t.description} asked for ${sgd(t.amount)}`, at: t.created_at, state: "done" },
        {
          label: "Held on your account",
          at: t.created_at,
          state: t.status === "pending" ? "now" : "done",
        },
        t.status === "cancelled"
          ? { label: "Released: the shop did not take it", at: t.posted_at, state: "done" }
          : {
              label: "Taken by the shop (posted)",
              at: t.posted_at,
              state: t.status === "posted" ? "done" : "off",
            },
      ]
    : [{ label: STATUS_TEXT[t.status], at: t.posted_at ?? t.created_at, state: t.status === "pending" ? "now" : "done" }];

  return (
    <div className="receipt" id={id}>
      <ol className="steps">
        {steps.map((s, i) => (
          <li key={i} className={`step ${s.state}`} aria-current={s.state === "now" ? "step" : undefined}>
            <span className="step-dot" aria-hidden="true" />
            <span>{s.label}</span>
            {s.at && s.state !== "off" && <span className="muted tiny">{when(s.at)}</span>}
            {s.state === "off" && <span className="muted tiny">When the shop captures it</span>}
          </li>
        ))}
      </ol>
      <dl className="slip">
        <div>
          <dt>Type</dt>
          <dd>{KIND_TEXT[t.kind]}</dd>
        </div>
        <div>
          <dt>Amount</dt>
          <dd className={t.status === "cancelled" ? "struck" : undefined}>{signed(t.amount)}</dd>
        </div>
        {t.balance_after !== null && (
          <div>
            <dt>Balance after</dt>
            <dd>{sgd(t.balance_after)}</dd>
          </div>
        )}
        {card && t.approved_with_code !== undefined && (
          <div>
            <dt>Approved with</dt>
            <dd>{t.approved_with_code ? "Your Kopi Bank code" : "Card details only"}</dd>
          </div>
        )}
        <div>
          <dt>Reference</dt>
          <dd className="mono">{t.reference}</dd>
        </div>
      </dl>
      {t.disputable &&
        (disputing ? (
          <DisputeForm
            payment={t}
            onCancel={() => setDisputing(false)}
            onDone={(a) => {
              setDisputing(false);
              onChange(a);
            }}
            onError={onError}
          />
        ) : (
          <div className="receipt-actions">
            <button
              type="button"
              className="btn small"
              onClick={() => setDisputing(true)}
              aria-label={`Dispute the payment to ${t.description}, ${signed(t.amount)}`}
            >
              Something wrong? Dispute
            </button>
          </div>
        ))}
    </div>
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
    <form className="form dispute-form" onSubmit={send} noValidate aria-labelledby="dispute-title">
      <h3 id="dispute-title">
        Dispute {signed(payment.amount)} at {payment.description}
      </h3>
      <fieldset className={error ? "field has-error" : "field"}>
        <legend>What went wrong?</legend>
        {(Object.keys(REASON_TEXT) as DisputeReason[]).map((r) => {
          const blocked = r === "fraudulent" && payment.approved_with_code;
          return (
            <label key={r} className={blocked ? "choice off" : reason === r ? "choice on" : "choice"}>
              <input
                type="radio"
                name="dispute-reason"
                value={r}
                checked={reason === r}
                onChange={() => setReason(r)}
                disabled={blocked}
              />
              <span>
                {REASON_TEXT[r]}
                {blocked && (
                  <span className="muted tiny block">
                    Not possible: this payment was approved with the code we texted you.
                  </span>
                )}
              </span>
            </label>
          );
        })}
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
