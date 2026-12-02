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
