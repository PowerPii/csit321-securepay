import { useState } from "react";
import type { Account, Dispute } from "./api";
import { bank } from "./api";
import { REASON_TEXT } from "./Activity";
import { sgd, when } from "./format";

const DISPUTE_STATUS: Record<Dispute["status"], string> = {
  open: "We gave you the money back and asked the shop to answer.",
  shop_answered: "The shop answered. Read it and tell us who is right.",
  resolved_for_you: "Closed: you keep the money.",
  resolved_for_shop: "Closed: the money went back to the shop.",
};

const STEPS = ["You disputed it", "The shop answers", "You decide", "Closed"];

/** Where a case has got to: the step it waits on, or past the end once closed. */
function stage(d: Dispute): number {
  if (d.status === "open") return 1;
  if (d.status === "shop_answered") return 2;
  return STEPS.length;
}

/** v2 chargebacks: the holder's disputes, each with where it has got to. When the shop has
 * answered, the holder reads the answer and decides. */
export default function Disputes({
  disputes,
  onDone,
  onError,
  onOpenActivity,
}: {
  disputes: Dispute[];
  onDone: (a: Account) => void;
  onError: (e: unknown) => void;
  onOpenActivity: () => void;
}) {
  const [busy, setBusy] = useState(false);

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
    <section className="box" aria-labelledby="disputes-title">
      <div className="section-head">
        <h2 id="disputes-title">Disputes</h2>
        <span className="muted tiny">{disputes.length === 1 ? "1 case" : `${disputes.length} cases`}</span>
      </div>
      {disputes.length === 0 ? (
        <div className="empty">
          <p>No disputes. If a card payment went wrong, open it in Activity and choose Dispute.</p>
          <button type="button" className="btn small" onClick={onOpenActivity}>
            Go to Activity
          </button>
        </div>
      ) : (
        <ul className="cases">
          {disputes.map((d) => {
            const at = stage(d);
            const live = d.status === "shop_answered";
            return (
              <li key={d.case_id} className={live ? "case live" : "case"}>
                <span className="case-head">
                  <strong>
                    {d.shop} · {sgd(d.amount)}
                  </strong>
                  <span className="muted tiny mono">Case {d.case_id}</span>
                </span>
                <span className="muted small">
                  {REASON_TEXT[d.reason]} · opened {when(d.created_at)}
                </span>
                <ol className="tracker" aria-label="Progress">
                  {STEPS.map((s, i) => (
                    <li
                      key={s}
                      className={i < at ? "done" : i === at ? "now" : undefined}
                      aria-current={i === at ? "step" : undefined}
                    >
                      {s}
                    </li>
                  ))}
                </ol>
                <span>{DISPUTE_STATUS[d.status]}</span>
                {live && (
                  <>
                    <figure className="answer">
                      <figcaption className="tiny muted">{d.shop} says</figcaption>
                      <blockquote>{d.shop_answer}</blockquote>
                    </figure>
                    <div className="pair">
                      <button type="button" className="btn" disabled={busy} onClick={() => decide(d, "shop_is_right")}>
                        The shop is right
                      </button>
                      <button
                        type="button"
                        className="btn primary"
                        disabled={busy}
                        onClick={() => decide(d, "keep_dispute")}
                      >
                        Keep my dispute
                      </button>
                    </div>
                    <span className="muted tiny">
                      If the shop is right, the {sgd(d.amount)} we gave back goes to the shop again.
                    </span>
                  </>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
