/** Money and dates the way a Singapore bank shows them. */

const money = new Intl.NumberFormat("en-SG", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

/** Cents to "S$1,234.56" (no sign). */
export function sgd(cents: number): string {
  return "S$" + money.format(Math.abs(cents) / 100);
}

/** Signed, for a statement line: "+S$10.00" or "−S$45.90". */
export function signed(cents: number): string {
  return `${cents < 0 ? "−" : "+"}${sgd(cents)}`;
}

const dateTime = new Intl.DateTimeFormat("en-SG", {
  day: "numeric",
  month: "short",
  hour: "numeric",
  minute: "2-digit",
  timeZone: "Asia/Singapore",
});

export function when(iso: string): string {
  return dateTime.format(new Date(iso));
}

export function expiry(month: number, year: number): string {
  return `${String(month).padStart(2, "0")}/${String(year % 100).padStart(2, "0")}`;
}

/** "4571 3012 3456 7890" */
export function grouped(number: string): string {
  return number.replace(/(\d{4})(?=\d)/g, "$1 ");
}

const dayKey = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Singapore" });
const dayLabel = new Intl.DateTimeFormat("en-SG", {
  weekday: "short",
  day: "numeric",
  month: "short",
  timeZone: "Asia/Singapore",
});
const clock = new Intl.DateTimeFormat("en-SG", {
  hour: "numeric",
  minute: "2-digit",
  timeZone: "Asia/Singapore",
});

/** The Singapore calendar day of a time, as "2026-12-13", for grouping a statement. */
export function day(iso: string): string {
  return dayKey.format(new Date(iso));
}

/** "Today", "Yesterday" or "Sat, 12 Dec": a statement's day heading. */
export function dayHeading(iso: string, now: Date = new Date()): string {
  const d = day(iso);
  if (d === dayKey.format(now)) return "Today";
  if (d === dayKey.format(new Date(now.getTime() - 86_400_000))) return "Yesterday";
  return dayLabel.format(new Date(iso));
}

/** "3:42 pm" */
export function time(iso: string): string {
  return clock.format(new Date(iso));
}
