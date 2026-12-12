import { useCallback, useEffect, useState, type FormEvent } from "react";
import { getSavedCards, removeSavedCard, saveCard, saveCardOptions, type SavedCard } from "../accountApi";
import { brandName, digitsOnly, formatCardNumber, formatExpiry, luhnOk, parseExpiry } from "../format";
import { PasskeyCancelled, passkeysSupported, signWithPasskey } from "../passkeys";
import { Field } from "../ui";
import { asError } from "./forms";

const date = (iso: string) =>
  new Date(iso).toLocaleDateString("en-SG", { day: "numeric", month: "short", year: "numeric" });
const mmyy = (m: number, y: number) => `${String(m).padStart(2, "0")}/${String(y % 100).padStart(2, "0")}`;

/** v2 network tokens: save a card as a token bound to this device's passkey, and remove it. */
export function SavedCardsPage({ onEnded, onAddPasskey }: { onEnded: () => void; onAddPasskey: () => void }) {
  const [rows, setRows] = useState<SavedCard[]>();
  const [limit, setLimit] = useState(5);
  const [hasPasskey, setHasPasskey] = useState(true);
  const [number, setNumber] = useState("");
  const [expiry, setExpiry] = useState("");
  const [cvc, setCvc] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [notice, setNotice] = useState<string>();
  const [busy, setBusy] = useState(false);
  const supported = passkeysSupported();

  const fail = useCallback((err: unknown) => {
    const x = asError(err);
    if (x.status === 401) onEnded();
    else {
      const field = { expiry_month: "expiry", expiry_year: "expiry" }[x.param ?? ""] ?? x.param ?? "form";
      setErrors({ [["number", "expiry", "cvc"].includes(field) ? field : "form"]: x.message });
    }
  }, [onEnded]);

  const load = useCallback(() => {
    getSavedCards()
      .then((r) => { setRows(r.data); setLimit(r.limit); setHasPasskey(r.has_passkey); })
      .catch(fail);
  }, [fail]);
  useEffect(load, [load]);

  async function onSave(ev: FormEvent) {
    ev.preventDefault();
    const found: Record<string, string> = {};
    if (!luhnOk(digitsOnly(number))) found.number = "Enter a valid card number.";
    const exp = parseExpiry(expiry);
    if (!exp) found.expiry = "Enter the expiry date as MM / YY.";
    if (!/^\d{3,4}$/.test(cvc)) found.cvc = "Enter the 3 or 4 digit security code.";
    setErrors(found);
    if (Object.keys(found).length || busy || !exp) return;
    setBusy(true);
    setNotice(undefined);
    try {
      const { options } = await saveCardOptions();
      const credential = await signWithPasskey(options);
      const saved = await saveCard({ number: digitsOnly(number), expiry_month: exp.month,
        expiry_year: exp.year, cvc }, credential);
      setNumber(""); setExpiry(""); setCvc("");
      setNotice(`Your ${brandName(saved.brand)} ending ${saved.last4} was saved. It pays only with "${saved.device}".`);
      load();
    } catch (err) {
      if (err instanceof PasskeyCancelled) setErrors({ form: "The card was not saved." });
      else fail(err);
    } finally {
      setBusy(false);
    }
  }

  async function onRemove(c: SavedCard) {
    setBusy(true);
    setErrors({});
    try {
      await removeSavedCard(c.id);
      setNotice(`The card ending ${c.last4} was removed. Its token no longer works.`);
      load();
    } catch (err) {
      fail(err);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="form">
      <h1>Saved cards</h1>
      <p className="muted small">
        Save a card to pay in one step with your passkey. SecurePay Bank swaps the card number for a
        network token that works only from the device with that passkey, and only with a new
        one-time code for each payment. Neither SecurePay nor the shop keeps your card number.
      </p>
      {notice && <p className="muted small" role="status">{notice}</p>}
      {errors.form && <p className="alert" role="alert">{errors.form}</p>}
      {rows === undefined ? (
        <p className="muted small">Loading…</p>
      ) : rows.length === 0 ? (
        <p className="muted small">You have no saved cards.</p>
      ) : (
        <ul className="passkey-list">
          {rows.map((c) => (
            <li key={c.id} className="row-between">
              <span>
                <strong>{brandName(c.brand)} •••• {c.last4}</strong>
                <span className="muted tiny">
                  {" "}· expires {mmyy(c.expiry_month, c.expiry_year)} · token •••• {c.network_token.last4}
                  {c.device ? ` · on "${c.device}"` : ""}
                  {c.last_used_at ? ` · last used ${date(c.last_used_at)}` : ` · saved ${date(c.created_at)}`}
                </span>
              </span>
              <button className="link" type="button" disabled={busy} onClick={() => onRemove(c)}
                aria-label={`Remove the card ending ${c.last4}`}>Remove</button>
            </li>
          ))}
        </ul>
      )}
      {!supported ? (
        <p className="muted small">This browser can't use passkeys, so it can't save cards. Try a recent Chrome, Safari, Edge or Firefox.</p>
      ) : !hasPasskey ? (
        <p className="muted small">
          A saved card is bound to a passkey. <button className="link" type="button" onClick={onAddPasskey}>Add a passkey</button> first.
        </p>
      ) : rows && rows.length >= limit ? (
        <p className="muted small">You have saved the most cards an account can have ({limit}). Remove one to save another.</p>
      ) : (
        <form onSubmit={onSave} noValidate className="form" aria-labelledby="save-card-title">
          <h2 id="save-card-title">Save a card</h2>
          <Field label="Card number" error={errors.number} id="save-number">
            <input id="save-number" inputMode="numeric" autoComplete="cc-number" placeholder="1234 5678 9012 3456"
              value={number} onChange={(e) => setNumber(formatCardNumber(e.target.value))} />
          </Field>
          <div className="pair">
            <Field label="Expiry" error={errors.expiry} id="save-expiry">
              <input id="save-expiry" inputMode="numeric" autoComplete="cc-exp" placeholder="MM / YY"
                value={expiry} onChange={(e) => setExpiry(formatExpiry(e.target.value))} />
            </Field>
            <Field label="CVV" error={errors.cvc} id="save-cvc">
              <input id="save-cvc" inputMode="numeric" autoComplete="cc-csc" placeholder="123" maxLength={4}
                value={cvc} onChange={(e) => setCvc(digitsOnly(e.target.value))} />
            </Field>
          </div>
          <button className="btn primary" type="submit" disabled={busy}>
            {busy ? "Saving…" : "Save with my passkey"}
          </button>
          <p className="muted tiny">Test cards only: no real money moves.</p>
        </form>
      )}
    </div>
  );
}
