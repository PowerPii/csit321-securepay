import { useEffect, useState } from "react";
import { Icon } from "./icons";

/** A small "Copy" button: card details and 3-D Secure codes are copied into a checkout, so
 * the bank makes that one tap. Says "Copied" for two seconds, in a live region. */
export default function Copy({ value, label }: { value: string; label: string }) {
  const [done, setDone] = useState(false);

  useEffect(() => {
    if (!done) return;
    const t = window.setTimeout(() => setDone(false), 2000);
    return () => window.clearTimeout(t);
  }, [done]);

  async function copy() {
    try {
      await navigator.clipboard.writeText(value);
      setDone(true);
    } catch {
      /* no clipboard (an old browser or a plain-http page): the value is on screen anyway */
    }
  }

  return (
    <button type="button" className="copy" onClick={copy} aria-label={done ? `${label} copied` : `Copy ${label}`}>
      <Icon name={done ? "check" : "copy"} />
      <span aria-hidden="true">{done ? "Copied" : "Copy"}</span>
    </button>
  );
}
