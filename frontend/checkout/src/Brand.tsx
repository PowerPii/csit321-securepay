/** The securepay. wordmark shown in the top bar of every customer page
 * (Slate rebrand: a lowercase name with a brass full stop, no separate symbol). */
export function Wordmark() {
  return (
    <span className="wordmark">
      <span>securepay</span>
      <span className="wordmark-dot">.</span>
    </span>
  );
}

/** The top bar's brand. Customer pages carry no test-mode or demo pill, so the checkout reads
 * like any live payment page (17 Dec 2026). */
export function Brand() {
  return (
    <span className="brand">
      <Wordmark />
    </span>
  );
}
