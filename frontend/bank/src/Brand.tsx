/** Kopi Bank's marks (docs/v2/BANK.md, "Look"). Drawn in SVG with attributes only, so the
 * CSP needs no inline styles. All decorative: the text beside them carries the meaning. */

/** A kopitiam cup seen from above: cream rim, ice-blue edge, coffee in the middle. The "o"
 * of the wordmark and the whole favicon. */
export function Cup({ className = "cup" }: { className?: string }) {
  return (
    <svg
      className={className}
      viewBox="0 0 20 20"
      aria-hidden="true"
      focusable="false"
    >
      <circle cx="10" cy="10" r="8" fill="#BFDDEC" />
      <circle cx="10" cy="10" r="5.6" fill="#5A3A26" />
      <ellipse cx="8.4" cy="8.2" rx="1.6" ry="1" fill="#F7F3EE" opacity=".45" />
    </svg>
  );
}

/** "Kopi Bank", with the cup as the "o". Screen readers hear the name once. */
export function Wordmark() {
  return (
    <span className="wordmark" role="img" aria-label="Kopi Bank">
      <span aria-hidden="true">K</span>
      <Cup />
      <span aria-hidden="true">pi</span>
      <span className="word-bank" aria-hidden="true">
        Bank
      </span>
    </span>
  );
}

/** Two ice cubes, outlined, for the corner of the debit card. */
export function IceCubes() {
  return (
    <svg
      className="card-ice"
      viewBox="0 0 46 40"
      aria-hidden="true"
      focusable="false"
    >
      <rect
        x="18"
        y="3"
        width="22"
        height="22"
        rx="5"
        transform="rotate(14 29 14)"
        fill="none"
        stroke="#BFDDEC"
        strokeWidth="2"
      />
      <rect
        x="4"
        y="16"
        width="18"
        height="18"
        rx="4"
        transform="rotate(-10 13 25)"
        fill="#BFDDEC"
        opacity=".85"
      />
      <path
        d="M9 21.5l3-.6"
        stroke="#fff"
        strokeWidth="1.6"
        strokeLinecap="round"
        opacity=".8"
      />
    </svg>
  );
}

/** A glass of kopi peng for the welcome page: condensed milk settled at the bottom, coffee
 * above it, ice on top, beads of water on the glass. */
export function Glass() {
  return (
    <svg
      className="glass"
      viewBox="0 0 92 132"
      aria-hidden="true"
      focusable="false"
    >
      <defs>
        <linearGradient id="kopi-coffee" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#6B4630" />
          <stop offset=".75" stopColor="#3B2A20" />
          <stop offset="1" stopColor="#2B1E17" />
        </linearGradient>
        <clipPath id="kopi-inside">
          <path d="M14 14h64l-7 110a6 6 0 0 1-6 5.6H27a6 6 0 0 1-6-5.6Z" />
        </clipPath>
      </defs>
      <path
        d="M58 2 50 70"
        stroke="#BFDDEC"
        strokeWidth="5"
        strokeLinecap="round"
      />
      <g clipPath="url(#kopi-inside)">
        <rect x="0" y="30" width="92" height="104" fill="url(#kopi-coffee)" />
        <path d="M0 108c16-5 30 4 46 0s30-6 46 0v30H0Z" fill="#EADBC8" />
        <path
          d="M0 104c16-4 30 3 46 0s30-5 46 0"
          fill="none"
          stroke="#C9A985"
          strokeWidth="2"
          opacity=".7"
        />
        <rect
          x="22"
          y="20"
          width="22"
          height="22"
          rx="4"
          transform="rotate(-12 33 31)"
          fill="#E6F1F7"
          opacity=".9"
        />
        <rect
          x="44"
          y="26"
          width="20"
          height="20"
          rx="4"
          transform="rotate(16 54 36)"
          fill="#BFDDEC"
          opacity=".9"
        />
        <rect
          x="30"
          y="42"
          width="18"
          height="18"
          rx="4"
          transform="rotate(6 39 51)"
          fill="#E6F1F7"
          opacity=".7"
        />
      </g>
      <path
        d="M14 14h64l-7 110a6 6 0 0 1-6 5.6H27a6 6 0 0 1-6-5.6Z"
        fill="none"
        stroke="#2B1E17"
        strokeWidth="3"
        strokeLinejoin="round"
      />
      <path
        d="M22 26l3 70"
        stroke="#fff"
        strokeWidth="3"
        strokeLinecap="round"
        opacity=".35"
      />
      <circle cx="70" cy="58" r="2" fill="#fff" opacity=".6" />
      <circle cx="66" cy="76" r="1.5" fill="#fff" opacity=".5" />
      <circle cx="69" cy="92" r="2.2" fill="#fff" opacity=".45" />
    </svg>
  );
}
