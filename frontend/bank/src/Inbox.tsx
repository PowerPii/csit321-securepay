import type { Message } from "./api";
import { Cup } from "./Brand";
import Copy from "./Copy";
import { time, when } from "./format";

const MESSAGE_STATUS: Record<Message["status"], string> = {
  pending: "Waiting for this code",
  authenticated: "Code used: payment approved",
  failed: "Too many wrong codes",
  expired: "Expired",
};

/** A 3-D Secure code set as six tiles, like the boxes a checkout asks for it in. Screen
 * readers hear the digits one by one. */
export function Code({ code }: { code: string }) {
  return (
    <span className="code" role="img" aria-label={`Code ${code.split("").join(" ")}`}>
      {code.split("").map((d, i) => (
        <span key={i} className="digit" aria-hidden="true">
          {d}
        </span>
      ))}
    </span>
  );
}

/** On the overview, while a checkout waits for a code: the newest waiting text, large, with
 * a copy button, so the shopper can go straight back to the checkout. */
export function WaitingCode({ message, onOpen }: { message: Message; onOpen: () => void }) {
  return (
    <section className="waiting" aria-labelledby="waiting-title">
      <div className="waiting-text">
        <h2 id="waiting-title">A checkout is waiting for your code</h2>
        <p>{message.text}</p>
        <p className="tiny waiting-meta">
          Sent {time(message.sent_at)} · Never share this code. Kopi Bank will never call to ask for it.
        </p>
      </div>
      <div className="waiting-code">
        <Code code={message.code} />
        <div className="waiting-actions">
          <Copy value={message.code} label="code" />
          <button type="button" className="link" onClick={onOpen}>
            All messages
          </button>
        </div>
      </div>
    </section>
  );
}

/** The bank's text messages, set like a phone's message thread: 3-D Secure codes for card
 * payments at a SecurePay checkout. There is no real phone in the sandbox, so they arrive
 * here. Newest first; a code still waiting stands out. */
export function Inbox({ messages }: { messages: Message[] }) {
  return (
    <section className="box thread" aria-labelledby="messages-title">
      <header className="thread-head">
        <span className="avatar" aria-hidden="true">
          <Cup className="avatar-cup" />
        </span>
        <span>
          <h2 id="messages-title">Messages</h2>
          <span className="muted tiny">Texts from Kopi Bank. In the sandbox they arrive here instead of on a phone.</span>
        </span>
      </header>
      {messages.length === 0 ? (
        <p className="empty">
          No texts yet. When a checkout asks Kopi Bank to check it's you, the code arrives here.
        </p>
      ) : (
        <ul className="bubbles">
          {messages.map((m) => (
            <li key={m.three_ds_id} className={m.status === "pending" ? "bubble live" : "bubble"}>
              <span className="bubble-text">{m.text}</span>
              {m.status === "pending" && (
                <span className="bubble-code">
                  <Code code={m.code} />
                  <Copy value={m.code} label="code" />
                </span>
              )}
              <span className="bubble-meta tiny">
                <span className={`dot ${m.status}`} aria-hidden="true" />
                {MESSAGE_STATUS[m.status]} · {when(m.sent_at)}
              </span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
