import { useCallback, useEffect, useState } from "react";
import { Account, bank, BankError } from "./api";
import ActivityList from "./Activity";
import CardPanel from "./CardPanel";
import Copy from "./Copy";
import Disputes from "./Disputes";
import Statements from "./Statements";
import { Inbox, WaitingCode } from "./Inbox";
import Pay from "./Pay";
import Receive from "./Receive";
import { sgd, time } from "./format";
import { Icon, IconName } from "./icons";

const REFRESH_MS = 10_000;
const TOP_UPS = [10_000, 50_000, 100_000];
/** Balances stop here (simulator apps/bank/personal.py). */
const CAP = 1_000_000;

export type Section = "overview" | "pay" | "receive" | "activity" | "messages" | "disputes";
const SECTIONS: { id: Section; label: string; icon: IconName }[] = [
  { id: "overview", label: "Overview", icon: "home" },
  { id: "pay", label: "Pay", icon: "send" },
  { id: "receive", label: "Receive", icon: "qr" },
  { id: "activity", label: "Activity", icon: "list" },
  { id: "messages", label: "Messages", icon: "chat" },
  { id: "disputes", label: "Disputes", icon: "scale" },
];

function fromHash(): Section {
  const h = window.location.hash.replace(/^#/, "");
  return SECTIONS.some((s) => s.id === h) ? (h as Section) : "overview";
}

type Props = {
  account: Account;
  onChange: (a: Account) => void;
  onSignedOut: () => void;
};

/** The signed-in bank, in six sections (the #hash keeps the place on reload). The account
 * refreshes every 10 seconds while the page is open, so a payment shows up on its own. */
export default function Banking({ account, onChange, onSignedOut }: Props) {
  const [section, setSection] = useState<Section>(fromHash);
  const [problem, setProblem] = useState<string | null>(null);
  const [updated, setUpdated] = useState(() => new Date().toISOString());

  useEffect(() => {
    const onHash = () => setSection(fromHash());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  const go = (s: Section) => {
    setSection(s);
    if (window.location.hash !== `#${s}`) window.history.replaceState(null, "", `#${s}`);
    window.scrollTo?.({ top: 0 });
  };

  const handle = useCallback(
    (e: unknown) => {
      if (e instanceof BankError && e.status === 401) onSignedOut();
      else setProblem(e instanceof BankError ? e.message : "Something went wrong.");
    },
    [onSignedOut],
  );

  const changed = useCallback(
    (a: Account) => {
      setProblem(null);
      setUpdated(new Date().toISOString());
      onChange(a);
    },
    [onChange],
  );

  const refresh = useCallback(() => {
    bank.account().then(changed).catch(handle);
  }, [changed, handle]);

  useEffect(() => {
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible") refresh();
    }, REFRESH_MS);
    return () => window.clearInterval(timer);
  }, [refresh]);

  const waiting = account.messages.filter((m) => m.status === "pending");
  const disputes = account.disputes ?? [];
  const toDecide = disputes.filter((d) => d.status === "shop_answered").length;
  const badge: Partial<Record<Section, number>> = { messages: waiting.length, disputes: toDecide };

  return (
    <div className="banking">
      <nav className="sections" aria-label="Online banking">
        {SECTIONS.map((s) => (
          <a
            key={s.id}
            href={`#${s.id}`}
            className={section === s.id ? "section on" : "section"}
            aria-current={section === s.id ? "page" : undefined}
            onClick={(e) => {
              e.preventDefault();
              go(s.id);
            }}
          >
            <Icon name={s.icon} />
            <span>{s.label}</span>
            {badge[s.id] ? (
              <span className="badge">
                {badge[s.id]}
                <span className="sr-only"> waiting</span>
              </span>
            ) : null}
          </a>
        ))}
      </nav>

      <div className="page">
        {problem && (
          <p className="alert" role="alert">
            {problem}
          </p>
        )}

        {section === "overview" && (
          <>
            <div className="hello">
              <div>
                <h1>Hello, {account.name.split(" ")[0]}</h1>
                <p className="muted small account-line">
                  {account.kind === "business" ? "Business account" : "Everyday account"}{" "}
                  <span className="mono">{account.account_number}</span>
                  <Copy value={account.account_number} label="account number" />
                </p>
              </div>
              <Updated at={updated} onRefresh={refresh} />
            </div>
            {waiting[0] && (
              <WaitingCode message={waiting[0]} onOpen={() => go("messages")} onDone={changed} onError={handle} />
            )}
            {toDecide > 0 && (
              <p className="notice">
                <span>
                  <strong>A shop answered your dispute.</strong> Read it and tell us who is right.
                </span>
                <button type="button" className="btn small" onClick={() => go("disputes")}>
                  Read the answer
                </button>
              </p>
            )}
            <div className="overview">
              <Balances account={account} onDone={changed} onError={handle} />
              <CardPanel card={account.card} name={account.name} onError={handle} />
              <section className="box recent" aria-labelledby="recent-title">
                <div className="section-head">
                  <h2 id="recent-title">Latest activity</h2>
                  <button type="button" className="link" onClick={() => go("activity")}>
                    See all
                  </button>
                </div>
                <ActivityList transactions={account.transactions} onChange={changed} onError={handle} limit={5} />
              </section>
            </div>
          </>
        )}

        {section === "activity" && (
          <section className="box" aria-labelledby="statement-title">
            <div className="section-head">
              <h1 id="statement-title" className="h2">
                Activity
              </h1>
              <Updated at={updated} onRefresh={refresh} />
            </div>
            <p className="muted small">
              Card payments are <strong>on hold</strong> while the shop has only authorised them, <strong>posted</strong>{" "}
              when it captures, and <strong>released</strong> if it cancels. Open a line for its receipt.
            </p>
            <ActivityList transactions={account.transactions} onChange={changed} onError={handle} filters level={2} />
          </section>
        )}
        {section === "activity" && <Statements onError={handle} />}

        {section === "pay" && <Pay account={account} onDone={changed} onError={handle} />}

        {section === "receive" && <Receive account={account} onDone={changed} onError={handle} />}

        {section === "messages" && <Inbox messages={account.messages} onDone={changed} onError={handle} />}

        {section === "disputes" && (
          <Disputes disputes={disputes} onDone={changed} onError={handle} onOpenActivity={() => go("activity")} />
        )}
      </div>
    </div>
  );
}

function Updated({ at, onRefresh }: { at: string; onRefresh: () => void }) {
  return (
    <span className="updated tiny muted">
      Updated {time(at)}
      <button type="button" className="icon-btn" onClick={onRefresh} aria-label="Refresh">
        <Icon name="refresh" />
      </button>
    </span>
  );
}

/** The money, as the glass: what can be spent, and how much of the balance card payments
 * are holding. The bar is drawn in SVG so its widths are attributes (the CSP has no
 * inline styles). Money can be added from here. */
function Balances({
  account,
  onDone,
  onError,
}: {
  account: Account;
  onDone: (a: Account) => void;
  onError: (e: unknown) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [added, setAdded] = useState<number | null>(null);
  const total = Math.max(account.balance, account.available + account.pending, 1);
  const free = Math.max(0, Math.round((account.available / total) * 1000));
  const held = Math.max(0, Math.round((account.pending / total) * 1000));

  async function add(amount: number) {
    setBusy(true);
    setAdded(null);
    try {
      onDone(await bank.topUp(amount));
      setAdded(amount);
    } catch (e) {
      onError(e);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="balance" aria-labelledby="balance-title">
      <h2 id="balance-title" className="balance-label">
        Available to spend
      </h2>
      <p className="big">{sgd(account.available)}</p>
      <svg className="meter" viewBox="0 0 1000 14" preserveAspectRatio="none" aria-hidden="true" focusable="false">
        <defs>
          <pattern id="held" width="14" height="14" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
            <rect width="14" height="14" fill="#BFDDEC" />
            <rect width="6" height="14" fill="#E6F1F7" />
          </pattern>
        </defs>
        <rect x="0" y="0" width="1000" height="14" rx="7" fill="#46332A" />
        {free > 0 && <rect x="0" y="0" width={free} height="14" rx="7" fill="#EADBC8" />}
        {held > 0 && <rect x={free} y="0" width={held} height="14" fill="url(#held)" />}
      </svg>
      <dl className="balance-facts">
        <div>
          <dt>
            <span className="key free" aria-hidden="true" />
            Balance
          </dt>
          <dd>{sgd(account.balance)}</dd>
        </div>
        <div>
          <dt>
            <span className="key held" aria-hidden="true" />
            On hold for card payments
          </dt>
          <dd>{sgd(account.pending)}</dd>
        </div>
      </dl>
      <div className="topup" role="group" aria-labelledby="topup-title">
        <span id="topup-title" className="tiny topup-label">
          Add money
        </span>
        <div className="topups">
          {TOP_UPS.map((amount) => (
            <button
              key={amount}
              type="button"
              className="btn ghost small"
              disabled={busy || account.balance + amount > CAP}
              onClick={() => add(amount)}
            >
              <Icon name="plus" />
              {sgd(amount)}
            </button>
          ))}
        </div>
        <span className="tiny topup-note" role="status">
          {added ? `Added ${sgd(added)}.` : "Pretend money, for trying payments. Balances stop at S$10,000."}
        </span>
      </div>
    </section>
  );
}
