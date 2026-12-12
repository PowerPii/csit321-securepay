import { useCallback, useEffect, useState, type FormEvent } from "react";
import { approveMandate, getMandates, mandateOptions, revokeMandate, type Mandate, type MandateList } from "../accountApi";
import { brandName, money } from "../format";
import { PasskeyCancelled, passkeysSupported, signWithPasskey } from "../passkeys";
import { Field } from "../ui";
import { asError } from "./forms";

const when = (iso: string) =>
  new Date(iso).toLocaleString("en-SG", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
const STATUS: Record<Mandate["status"], string> = {
  active: "Active", pending: "Waiting for your passkey", revoked: "Revoked", expired: "Ended",
};
const FIELD_FOR: Record<string, string> = { per_payment_limit: "perPayment", total_limit: "total" };

/** "S$ 12.50" or "12.5" -> cents; NaN when it is not an amount. */
export function toCents(text: string): number {
  const clean = text.replace(/^\s*S?\$?\s*/i, "").replace(/,/g, "").trim();
  if (!/^\d+(\.\d{1,2})?$/.test(clean)) return NaN;
  return Math.round(parseFloat(clean) * 100);
}

/** v2 agentic payments: let an AI agent pay one shop, inside limits, approved with a passkey. */
export function AgentsPage({ onEnded, onSavedCards }: { onEnded: () => void; onSavedCards: () => void }) {
  const [list, setList] = useState<MandateList>();
  const [name, setName] = useState("");
  const [key, setKey] = useState("");
  const [shop, setShop] = useState("");
  const [card, setCard] = useState("");
  const [perPayment, setPerPayment] = useState("50.00");
  const [total, setTotal] = useState("50.00");
  const [days, setDays] = useState("7");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [notice, setNotice] = useState<string>();
  const [busy, setBusy] = useState(false);

  const fail = useCallback((err: unknown) => {
    const x = asError(err);
    if (x.status === 401) onEnded();
    else {
      const field = FIELD_FOR[x.param ?? ""] ?? { agent_name: "name", agent_key: "key", merchant: "shop", saved_card: "card", days: "days" }[x.param ?? ""];
      setErrors({ [field ?? "form"]: x.message });
    }
  }, [onEnded]);

  const load = useCallback(() => {
    getMandates().then((r) => {
      setList(r);
      setShop((s) => s || r.shops[0]?.id || "");
      setCard((c) => c || r.cards[0]?.id || "");
    }).catch(fail);
  }, [fail]);
  useEffect(load, [load]);

  async function onGive(ev: FormEvent) {
    ev.preventDefault();
    const found: Record<string, string> = {};
    const per = toCents(perPayment);
    const all = toCents(total);
    if (!name.trim()) found.name = "Give the agent a name.";
    if (!/^[A-Za-z0-9_-]{43}$/.test(key.trim())) found.key = "Paste the agent's public key: 43 characters.";
    if (Number.isNaN(per)) found.perPayment = "Enter an amount, like 50.00.";
    if (Number.isNaN(all)) found.total = "Enter an amount, like 50.00.";
    if (!found.perPayment && !found.total && per > all) found.perPayment = "Keep this at or under the total.";
    setErrors(found);
    if (Object.keys(found).length || busy) return;
    setBusy(true);
    setNotice(undefined);
    try {
      const { mandate, options } = await mandateOptions({
        agent_name: name.trim(), agent_key: key.trim(), merchant: shop, saved_card: card,
        per_payment_limit: per, total_limit: all, days: Number(days),
      });
      const credential = await signWithPasskey(options);
      const active = await approveMandate(mandate.id, credential);
      setName(""); setKey("");
      setNotice(`"${active.agent.name}" may now pay ${active.shop.name}: up to ${money(active.per_payment_limit)} a payment and ${money(active.total_limit)} in total. Give the agent this mandate ID: ${active.id}`);
      load();
    } catch (err) {
      if (err instanceof PasskeyCancelled) setErrors({ form: "Nothing was given: the passkey was cancelled." });
      else fail(err);
    } finally {
      setBusy(false);
    }
  }

  async function onRevoke(m: Mandate) {
    setBusy(true);
    setErrors({});
    try {
      await revokeMandate(m.id);
      setNotice(`"${m.agent.name}" can no longer pay with this mandate.`);
      load();
    } catch (err) {
      fail(err);
    } finally {
      setBusy(false);
    }
  }

  const mandates = list?.data;
  return (
    <div className="form">
      <h1>AI agents</h1>
      <p className="muted small">
        Let an AI agent shop for you. You choose the shop, the card and the limits, and approve them with your passkey.
        The agent signs every payment with its own key; SecurePay refuses anything outside your limits before it reaches
        your bank, and you can revoke the mandate at any time.
      </p>
      {notice && <p className="muted small" role="status">{notice}</p>}
      {errors.form && <p className="alert" role="alert">{errors.form}</p>}
      {mandates === undefined ? (
        <p className="muted small">Loading…</p>
      ) : mandates.length === 0 ? (
        <p className="muted small">You have not given any agent a mandate.</p>
      ) : (
        <ul className="mandate-list">
          {mandates.map((m) => (
            <li key={m.id} className="mandate">
              <div className="row-between">
                <span>
                  <strong>{m.agent.name}</strong>
                  <span className="muted tiny"> · {m.shop.name} · {brandName(m.card.brand)} •••• {m.card.last4} · {STATUS[m.status]}</span>
                </span>
                {m.status === "active" && (
                  <button className="link" type="button" disabled={busy} onClick={() => onRevoke(m)}
                    aria-label={`Revoke the mandate for ${m.agent.name}`}>Revoke</button>
                )}
              </div>
              <p className="muted tiny">
                {money(m.spent)} of {money(m.total_limit)} used · up to {money(m.per_payment_limit)} a payment ·
                {m.status === "active" ? ` until ${when(m.valid_until)}` : ""} · {m.id}
              </p>
              {m.attempts.length > 0 && (
                <ul className="attempts" aria-label={`What ${m.agent.name} did`}>
                  {m.attempts.map((a) => (
                    <li key={a.created_at + a.amount} className={a.outcome}>
                      {when(a.created_at)} · {money(a.amount)} · {a.outcome === "paid"
                        ? `paid${a.payment ? ` (${a.payment.reference}, ${a.payment.status})` : ""}`
                        : `refused: ${a.message ?? a.reason}`}
                    </li>
                  ))}
                </ul>
              )}
            </li>
          ))}
        </ul>
      )}
      {list && (!passkeysSupported() ? (
        <p className="muted small">This browser can't use passkeys, so it can't approve a mandate.</p>
      ) : list.cards.length === 0 ? (
        <p className="muted small">
          An agent pays with one of your saved cards. <button className="link" type="button" onClick={onSavedCards}>Save a card</button> first.
        </p>
      ) : list.shops.length === 0 ? (
        <p className="muted small">An agent can only pay shops you have paid yourself while signed in. Make a payment first.</p>
      ) : (
        <form onSubmit={onGive} noValidate className="form" aria-labelledby="give-mandate-title">
          <h2 id="give-mandate-title">Give an agent a mandate</h2>
          <Field label="Agent name" error={errors.name} id="agent-name">
            <input id="agent-name" maxLength={60} placeholder="Shopping assistant" value={name} onChange={(e) => setName(e.target.value)} />
          </Field>
          <Field label="Agent public key" error={errors.key} id="agent-key">
            <input id="agent-key" spellCheck={false} autoComplete="off" placeholder="43 characters, from the agent"
              value={key} onChange={(e) => setKey(e.target.value)} />
          </Field>
          <div className="pair">
            <Field label="Shop" error={errors.shop} id="agent-shop">
              <select id="agent-shop" value={shop} onChange={(e) => setShop(e.target.value)}>
                {list.shops.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
              </select>
            </Field>
            <Field label="Card" error={errors.card} id="agent-card">
              <select id="agent-card" value={card} onChange={(e) => setCard(e.target.value)}>
                {list.cards.map((c) => <option key={c.id} value={c.id}>{brandName(c.brand)} •••• {c.last4}</option>)}
              </select>
            </Field>
          </div>
          <div className="pair">
            <Field label="Most per payment (S$)" error={errors.perPayment} id="agent-per">
              <input id="agent-per" inputMode="decimal" value={perPayment} onChange={(e) => setPerPayment(e.target.value)} />
            </Field>
            <Field label="Total (S$)" error={errors.total} id="agent-total">
              <input id="agent-total" inputMode="decimal" value={total} onChange={(e) => setTotal(e.target.value)} />
            </Field>
          </div>
          <Field label="Days" error={errors.days} id="agent-days">
            <select id="agent-days" value={days} onChange={(e) => setDays(e.target.value)}>
              {[1, 7, 14, list.limits.days].filter((d, i, a) => a.indexOf(d) === i).map((d) => (
                <option key={d} value={d}>{d === 1 ? "1 day" : `${d} days`}</option>
              ))}
            </select>
          </Field>
          <button className="btn primary" type="submit" disabled={busy}>
            {busy ? "Approving…" : "Approve with my passkey"}
          </button>
          <p className="muted tiny">Test cards only: no real money moves.</p>
        </form>
      ))}
    </div>
  );
}
