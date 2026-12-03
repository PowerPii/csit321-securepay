import { jsonClient } from "./http";
export { ApiError } from "./http";

// The hosted checkout API (gateway/apps/checkout). Same origin, JSON only, session-bound:
// the browser sends card details and "pay"; it can never set merchant, amount or currency.

export type Result =
  | "open"
  | "processing"
  | "verification_required"
  | "approved"
  | "declined"
  | "not_completed"
  | "verification_failed"
  | "pending"
  | "cancelled"
  | "expired"
  | "unavailable";

export interface Session {
  session_id: string;
  status: string;
  result: Result;
  merchant: { name: string };
  amount: number;
  currency: string;
  order_reference: string;
  description: string | null;
  line_items: { name: string; quantity: number; unit_amount: number }[] | null;
  reference: string | null;
  email_required: boolean;
  customer_email_masked: string | null;
  card: { brand: string; last4: string } | null;
  expires_at: string;
  submitted_at: string | null;
  authorised_at: string | null;
  return_url: string;
  verification: Verification | null;
}

// Present while the payment waits for the emailed code (C5).
export interface Verification {
  sent_to: string | null;
  code_expires_at: string;
  attempts_remaining: number;
  resend_available_at: string | null; // null: no more codes can be sent
}

export interface CardInput {
  number: string;
  expiry_month: number;
  expiry_year: number;
  cvc: string;
  email?: string;
  privacy_consent: true; // FR-ACC-12: the gateway refuses the card without it
}

// UC-10 / FR-CHK-03: the amount and currency this page showed. The gateway compares them
// with the payment the merchant created and refuses (amount_mismatch) if they differ; it
// always charges the stored amount, never this one.
export interface ShownAmount {
  amount: number;
  currency: string;
}

const request = jsonClient("/checkout");
const call = (path: string, init?: RequestInit) => request<Session>(path, init);

export const getSession = (sessionId: string) => call(encodeURIComponent(sessionId));

export const addCard = (sessionId: string, card: CardInput & ShownAmount) =>
  call(`${encodeURIComponent(sessionId)}/card`, { method: "POST", body: JSON.stringify(card) });

export const submit = (sessionId: string, shown: ShownAmount) =>
  call(`${encodeURIComponent(sessionId)}/submit`, { method: "POST", body: JSON.stringify(shown) });

export const verify = (sessionId: string, code: string) =>
  call(`${encodeURIComponent(sessionId)}/verify`, { method: "POST", body: JSON.stringify({ code }) });

export const resendCode = (sessionId: string) =>
  call(`${encodeURIComponent(sessionId)}/verify/resend`, { method: "POST", body: "{}" });
