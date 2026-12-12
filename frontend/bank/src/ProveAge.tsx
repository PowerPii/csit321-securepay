import { FormEvent, useState } from "react";
import { Account, bank, BankError } from "./api";

/** What the gateway's checkout asks, packed in the link's #fragment (docs/v2/ZK-AGE.md). */
export type AgeRequest = {
  shop: string;
  minimum_age: number;
  cutoff: number;
  challenge: string;
  return: string;
};

const b64urlDecode = (s: string) => {
  const padded = s.replace(/-/g, "+").replace(/_/g, "/") + "=".repeat((4 - (s.length % 4)) % 4);
  return decodeURIComponent(
    Array.from(atob(padded), (c) => "%" + c.charCodeAt(0).toString(16).padStart(2, "0")).join(""),
  );
};
export const b64urlEncode = (s: string) =>
  btoa(String.fromCharCode(...new TextEncoder().encode(s)))
    .replace(/\+/g, "-")
    .replace(/\//g, "_")
    .replace(/=+$/, "");

/** Only a SecurePay checkout page may get the proof back: gateway.<our domain>/pay/cs_...
 * (or localhost while developing). */
export function returnAllowed(url: string, bankHost: string = window.location.host): boolean {
  let u: URL;
  try {
    u = new URL(url);
  } catch {
    return false;
  }
  if (!/^\/pay\/cs_[0-9A-Za-z]{24}$/.test(u.pathname) || u.search || u.hash) return false;
  if (u.hostname === "localhost" || u.hostname === "127.0.0.1") return true;
  const parent = bankHost.replace(/^bank\./, "");
  return u.protocol === "https:" && u.host === `gateway.${parent}`;
}

export function parseRequest(hash: string): AgeRequest | null {
  try {
    const r = JSON.parse(b64urlDecode(hash.replace(/^#/, "")));
    if (
      r?.v === 1 &&
      typeof r.shop === "string" && r.shop.length <= 120 &&
      Number.isInteger(r.minimum_age) && r.minimum_age >= 13 && r.minimum_age <= 30 &&
      Number.isInteger(r.cutoff) && r.cutoff > 19000000 && r.cutoff < 30000000 &&
      typeof r.challenge === "string" && /^[0-9]{1,77}$/.test(r.challenge) &&
      typeof r.return === "string" && returnAllowed(r.return)
    ) {
      return { shop: r.shop, minimum_age: r.minimum_age, cutoff: r.cutoff, challenge: r.challenge, return: r.return };
    }
  } catch {
    /* not a request */
  }
  return null;
}

type Stage = "ask" | "proving" | "too_young" | "error";

/** "Are you 18 or over?" for a shop, answered with a zero-knowledge proof made right here:
 * the shop learns yes, never the date of birth (docs/v2/ZK-AGE.md). */
export default function ProveAge({
  request,
  account,
  onChange,
}: {
  request: AgeRequest | null;
  account: Account;
  onChange: (a: Account) => void;
}) {
  const [stage, setStage] = useState<Stage>("ask");
  const [error, setError] = useState<string | null>(null);
  const [birthDate, setBirthDate] = useState("");

  if (!request) {
    return (
      <section className="box">
        <h1>Prove your age</h1>
        <p>This link is not complete. Go back to the shop and try again from its checkout.</p>
      </section>
    );
  }
  const back = () => window.location.assign(request.return);

  async function addBirthDate(e: FormEvent) {
    e.preventDefault();
    setError(null);
    try {
      onChange(await bank.setBirthDate(birthDate));
    } catch (err) {
      setError(err instanceof BankError ? err.message : "Something went wrong.");
    }
  }

  async function prove() {
    if (!request) return;
    setStage("proving");
    setError(null);
    try {
      const w = await bank.ageCredential();
      if (w.birth > request.cutoff) {
        setStage("too_young");
        return;
      }
      const commitment = JSON.parse(w.credential).commitment as string;
      const { groth16 } = await import("snarkjs");
      const { proof, publicSignals } = await groth16.fullProve(
        { birth: w.birth, salt: w.salt, commitment, cutoff: request.cutoff, challenge: request.challenge },
        "/zk/age.wasm",
        "/zk/age.zkey",
        undefined,
        undefined,
        { singleThread: true },
      );
      const answer = { proof, public_signals: publicSignals, credential: w.credential, signature: w.signature };
      window.location.assign(`${request.return}#age_proof=${b64urlEncode(JSON.stringify(answer))}`);
    } catch (err) {
      setStage("error");
      setError(err instanceof BankError ? err.message : "The proof could not be made. Please try again.");
    }
  }

  return (
    <section className="box prove-age" aria-labelledby="prove-title">
      <h1 id="prove-title">Prove you are {request.minimum_age} or over</h1>
      <p>
        <strong>{request.shop}</strong> asks whether you are {request.minimum_age} or over. We answer with a
        zero-knowledge proof made here in your browser: the shop and SecurePay learn <em>yes</em>, and never your
        date of birth.
      </p>
      {!account.birth_date_on_file ? (
        <form onSubmit={addBirthDate} className="form">
          <p>We do not have your date of birth yet. In this sandbox you can add it once yourself.</p>
          <div className={error ? "field has-error" : "field"}>
            <label htmlFor="birth-date">Date of birth</label>
            <input
              id="birth-date"
              type="date"
              required
              value={birthDate}
              onChange={(e) => setBirthDate(e.target.value)}
              aria-invalid={error ? true : undefined}
              aria-describedby={error ? "birth-error" : undefined}
            />
            {error && (
              <span className="error" id="birth-error" role="alert">
                {error}
              </span>
            )}
          </div>
          <button type="submit" className="btn primary">
            Save date of birth
          </button>
        </form>
      ) : stage === "too_young" ? (
        <>
          <p role="alert">
            The date of birth we have for you says you are under {request.minimum_age}, so we cannot confirm it.
            The shop is told nothing more.
          </p>
          <button type="button" className="btn primary" onClick={back}>
            Back to the shop
          </button>
        </>
      ) : (
        <>
          {error && (
            <p className="alert" role="alert">
              {error}
            </p>
          )}
          <div className="topups">
            <button type="button" className="btn primary" onClick={prove} disabled={stage === "proving"}>
              {stage === "proving" ? "Making the proof…" : "Prove it"}
            </button>
            <button type="button" className="btn" onClick={back} disabled={stage === "proving"}>
              Cancel
            </button>
          </div>
          {stage === "proving" && (
            <p className="muted small" role="status">
              Working it out on your device. This takes a second or two.
            </p>
          )}
        </>
      )}
    </section>
  );
}
