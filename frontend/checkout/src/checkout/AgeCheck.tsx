// v2 ZK age proofs (docs/v2/ZK-AGE.md): an age-restricted order. The shopper proves they are
// old enough on their bank's own page; the bank's page makes a zero-knowledge proof there and
// sends it back here in the link's #fragment. This page passes it to the gateway. Neither
// ever sees the date of birth.
import { useEffect, useState } from "react";
import { sendAgeProof, type Session } from "../api";

const PREFIX = "#age_proof=";

export function proofFromHash(hash: string): Record<string, unknown> | null {
  if (!hash.startsWith(PREFIX)) return null;
  try {
    const b64 = hash.slice(PREFIX.length).replace(/-/g, "+").replace(/_/g, "/");
    const text = new TextDecoder().decode(Uint8Array.from(atob(b64 + "=".repeat((4 - (b64.length % 4)) % 4)), (c) => c.charCodeAt(0)));
    const data = JSON.parse(text);
    return data && typeof data === "object" ? data : null;
  } catch {
    return null;
  }
}

interface Props {
  sessionId: string;
  session: Session;
  onUpdate: (session: Session) => void;
}

export function AgeCheck({ sessionId, session, onUpdate }: Props) {
  const age = session.age_check!;
  const [state, setState] = useState<"idle" | "checking" | "failed">(() =>
    window.location.hash.startsWith(PREFIX) ? "checking" : "idle");
  const [message, setMessage] = useState<string | null>(null);

  useEffect(() => {
    const proof = proofFromHash(window.location.hash);
    if (!window.location.hash.startsWith(PREFIX)) return;
    window.history.replaceState(null, "", window.location.pathname + window.location.search);
    if (!proof) {
      setState("failed");
      setMessage("Your bank's answer was incomplete. Please try again.");
      return;
    }
    sendAgeProof(sessionId, proof)
      .then((s) => onUpdate(s))
      .catch((e: Error) => {
        setState("failed");
        setMessage(e.message || "Your bank's proof could not be checked. Please try again.");
      });
  }, [sessionId, onUpdate]);

  return (
    <div className="form age-check" aria-labelledby="age-title">
      <h1 id="age-title">Are you {age.minimum_age} or over?</h1>
      <p className="muted">
        {session.merchant.name} sells age-restricted goods, so you need to show you are {age.minimum_age} or over
        before paying. Your bank answers with a zero-knowledge proof: the shop learns only that you are old enough,
        never your date of birth.
      </p>
      {state === "checking" && <p role="status">Checking your bank's proof…</p>}
      {message && <p className="alert" role="alert">{message}</p>}
      {age.prove_url ? (
        <a className="btn primary" href={age.prove_url} aria-disabled={state === "checking" || undefined}>
          Prove it with SecurePay Bank
        </a>
      ) : (
        <p className="alert" role="alert">Age checks are not available right now. Please try again later.</p>
      )}
      <a className="cancel-link" href={session.return_url}>
        Cancel and return to {session.merchant.name}
      </a>
    </div>
  );
}
