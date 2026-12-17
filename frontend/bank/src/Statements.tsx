import { useEffect, useState } from "react";
import { bank, Statement } from "./api";

type Props = { onError: (e: unknown) => void };

/** v2 monthly statements: a PDF for each month the account has been open, newest first. The
 * current month is "to date" until it ends. */
export default function Statements({ onError }: Props) {
  const [statements, setStatements] = useState<Statement[] | null>(null);

  useEffect(() => {
    let live = true;
    bank
      .statements()
      .then((list) => live && setStatements(list.data))
      .catch((e) => live && onError(e));
    return () => {
      live = false;
    };
  }, [onError]);

  return (
    <section className="box" aria-labelledby="statements-title">
      <h2 id="statements-title">Monthly statements</h2>
      <p className="muted small">
        Every posted transaction in the month, with your opening and closing
        balance.
      </p>
      {statements === null ? (
        <p className="muted small">Loading…</p>
      ) : (
        <ul className="statements">
          {statements.map((s) => (
            <li key={s.month}>
              <span className="statement-month">
                {s.label}
                {!s.complete && <span className="pill">To date</span>}
              </span>
              <a
                className="btn small"
                href={s.pdf_url}
                download={s.filename}
                aria-label={`Download the statement for ${s.label} (PDF)`}
              >
                PDF
              </a>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
