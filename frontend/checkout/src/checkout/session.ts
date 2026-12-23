import { useEffect, useRef, useState } from "react";
import { getSession, type Session } from "../api";

export interface SessionFormProps {
  sessionId: string;
  session: Session;
  onUpdate: (session: Session, checking?: boolean, error?: string) => void;
}

/** After the first reload at expiry, how long to wait before asking again while the server
 *  still says the checkout is open (the phone's clock can run ahead of the server's). */
export const EXPIRY_RETRY_MS = 5_000;

/** Keep countdowns current and reload the result when the checkout expires. */
export function useSessionExpiry({ sessionId, session, onUpdate }: SessionFormProps) {
  const [now, setNow] = useState(Date.now());
  // The parent passes a new onUpdate on every render; keep the latest without re-running
  // the effect below, which used to send a request on every render once expired.
  const update = useRef(onUpdate);
  update.current = onUpdate;
  const lastAsked = useRef<number | null>(null);
  const asking = useRef(false);
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);
  const expired = Date.parse(session.expires_at) <= now;
  useEffect(() => {
    if (!expired || asking.current) return;
    if (lastAsked.current !== null && now - lastAsked.current < EXPIRY_RETRY_MS) return;
    lastAsked.current = now;
    asking.current = true;
    getSession(sessionId)
      .then((next) => update.current(next))
      .catch(() => undefined)
      .finally(() => { asking.current = false; });
  }, [expired, now, sessionId]);
  return now;
}
