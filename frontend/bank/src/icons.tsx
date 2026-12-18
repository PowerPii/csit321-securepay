/** Small line icons for Kopi Bank, drawn with attributes only (the CSP allows no inline
 * styles). All decorative: the text beside each one carries the meaning. */

type IconProps = { name: IconName; className?: string };

export type IconName =
  | "home"
  | "list"
  | "chat"
  | "scale"
  | "plus"
  | "card"
  | "copy"
  | "check"
  | "arrow-in"
  | "arrow-out"
  | "refund"
  | "shield"
  | "eye"
  | "refresh"
  | "chevron"
  | "send"
  | "qr";

const PATHS: Record<IconName, string> = {
  home: "M4 10.5 12 4l8 6.5V20a1 1 0 0 1-1 1h-5v-6h-4v6H5a1 1 0 0 1-1-1Z",
  list: "M8 6h12M8 12h12M8 18h12M4 6h.01M4 12h.01M4 18h.01",
  chat: "M4 5h16v11H9l-5 4Z",
  scale: "M12 4v16M6 20h12M5 8h14M5 8l-3 6a3 3 0 0 0 6 0Zm14 0-3 6a3 3 0 0 0 6 0Z",
  plus: "M12 5v14M5 12h14",
  card: "M3 6h18v12H3ZM3 10h18M7 15h4",
  copy: "M9 9h11v11H9ZM5 15H4V4h11v1",
  check: "M5 12.5 10 17l9-10",
  "arrow-in": "M12 4v14m0 0-5-5m5 5 5-5M5 20h14",
  "arrow-out": "M12 20V6m0 0-5 5m5-5 5 5M5 4h14",
  refund: "M9 7H5V3M5.5 7A8 8 0 1 1 4 12",
  shield: "M12 3 5 6v6c0 4.5 3 7.5 7 9 4-1.5 7-4.5 7-9V6Z",
  eye: "M2 12s3.5-6 10-6 10 6 10 6-3.5 6-10 6S2 12 2 12Zm10 3a3 3 0 1 0 0-6 3 3 0 0 0 0 6Z",
  refresh: "M20 11a8 8 0 0 0-14.5-4.5L4 8m0-4v4h4M4 13a8 8 0 0 0 14.5 4.5L20 16m0 4v-4h-4",
  chevron: "m9 6 6 6-6 6",
  send: "M4 12 20 4l-6 16-3-7Zm7 1 9-9",
  qr: "M4 4h6v6H4ZM14 4h6v6h-6ZM4 14h6v6H4ZM14 14h2v2h-2ZM18 18h2v2h-2ZM14 18h2M18 14h2",
};

export function Icon({ name, className = "icon" }: IconProps) {
  return (
    <svg className={className} viewBox="0 0 24 24" aria-hidden="true" focusable="false">
      <path
        d={PATHS[name]}
        fill="none"
        stroke="currentColor"
        strokeWidth="1.8"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}
