import { jsonClient, READ_TIMEOUT_MS, type RequestOptions } from "./http";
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
  /** v2: true when the merchant used a live key. Older gateways leave it out (test). */
  livemode?: boolean;
  amount: number;
  currency: string;
  order_reference: string;
  description: string | null;
  line_items: { name: string; quantity: number; unit_amount: number }[] | null;
  reference: string | null;
  email_required: boolean;
  customer_email_masked: string | null;
  /** v2 network tokens: `network_token_last4` when a saved card's token paid. */
  card: { brand: string; last4: string; network_token_last4?: string | null } | null;
  expires_at: string;
  submitted_at: string | null;
  authorised_at: string | null;
  return_url: string;
  verification: Verification | null;
  /** v2 ZK age proofs (docs/v2/ZK-AGE.md): the shop sells age-restricted goods. */
  age_check?: AgeCheck | null;
  /** v2 simulated PayNow (docs/v2/PAYNOW.md). Older gateways leave both out (card). */
  payment_method?: "card" | "paynow";
  paynow?: PayNowQr | null;
}

/** v2 simulated PayNow: the QR while the shopper can pay it at Kopi Bank. */
export interface PayNowQr {
  /** `waiting` until the shopper pays at the bank; then the payment goes ahead. */
  status: "waiting" | "paid";
  /** An SVG data URI of the QR, only while waiting. */
  qr_svg: string | null;
  /** The same link as the QR, for a shopper on the phone they bank on. */
  bank_url: string | null;
  bank: string;
  reference: string;
  expires_at: string;
}

export interface AgeCheck {
  minimum_age: number;
  verified: boolean;
  /** Kopi Bank's "Prove your age" page, with this payment's request in the #fragment. */
  prove_url: string | null;
}

// Present while the payment waits for the emailed code (C5).
export interface Verification {
  /** v2: the signed-in shopper can approve with a passkey instead of the code. */
  passkey?: boolean;
  /** v2: false until a code is emailed (a passkey shopper asks for one only if needed). */
  code_sent?: boolean;
  sent_to: string | null;
  code_expires_at: string;
  attempts_remaining: number;
  resend_available_at: string | null; // null: no more codes can be sent
  /** v2: who checks the shopper: the card's bank (3-D Secure), a passkey or the email code. */
  method?: "three_ds" | "passkey" | "email_code";
  /** v2 3-D Secure: the bank's challenge, drawn by the checkout (docs/v2/THREE-DS.md). */
  issuer_challenge?: IssuerChallenge | null;
}

export interface IssuerChallenge {
  bank: string;
  card_last4: string;
  phone_hint: string;
  /** v2 bank sandbox: where the bank's text went. `bank_app`: the card has an account at
   * Kopi Bank, so the text is in its online banking inbox (docs/v2/BANK.md). */
  delivery?: "simulated_text" | "bank_app";
  /** The simulator has no phone, so the bank's text message is shown on the page. */
  simulated_text_code: string | null;
  /** v2 bank sandbox: the bank's online banking, where the code is (bank_app only). */
  bank_app_url?: string | null;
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
const call = (path: string, init?: RequestOptions) => request<Session>(path, init);

export const getSession = (sessionId: string) => call(encodeURIComponent(sessionId));

export const addCard = (sessionId: string, card: CardInput & ShownAmount) =>
  call(`${encodeURIComponent(sessionId)}/card`, { method: "POST", body: JSON.stringify(card) });

export const submit = (sessionId: string, shown: ShownAmount) =>
  call(`${encodeURIComponent(sessionId)}/submit`, { method: "POST", body: JSON.stringify(shown) });

// v2 simulated PayNow (docs/v2/PAYNOW.md): show a QR for this payment, ask whether the
// shopper has paid it at Kopi Bank, or go back to paying by card.
export const startPayNow = (sessionId: string, body: ShownAmount & { privacy_consent: true; email?: string }) =>
  call(`${encodeURIComponent(sessionId)}/paynow`, { method: "POST", body: JSON.stringify(body) });

export const checkPayNow = (sessionId: string) =>
  call(`${encodeURIComponent(sessionId)}/paynow/check`, { method: "POST", body: "{}", timeoutMs: READ_TIMEOUT_MS });

export const cancelPayNow = (sessionId: string) =>
  call(`${encodeURIComponent(sessionId)}/paynow/cancel`, { method: "POST", body: "{}" });

// v2 ZK age proofs: what Kopi Bank's page sent back (proof, never a birth date).
export const sendAgeProof = (sessionId: string, proof: Record<string, unknown>) =>
  call(`${encodeURIComponent(sessionId)}/age-proof`, { method: "POST", body: JSON.stringify(proof) });

export const verify = (sessionId: string, code: string) =>
  call(`${encodeURIComponent(sessionId)}/verify`, { method: "POST", body: JSON.stringify({ code }) });

// v2: the shopper may approve the payment in the Kopi Bank app instead of typing the code;
// asked every few seconds while the bank's challenge shows.
export const checkBankApproval = (sessionId: string) =>
  call(`${encodeURIComponent(sessionId)}/verify/check`, { method: "POST", body: "{}", timeoutMs: READ_TIMEOUT_MS });

export const resendCode = (sessionId: string) =>
  call(`${encodeURIComponent(sessionId)}/verify/resend`, { method: "POST", body: "{}" });

// v2 passkeys: approve the payment with the signed-in shopper's passkey instead of a code.
export const passkeyOptions = (sessionId: string) =>
  request<{ options: Record<string, unknown> }>(`${encodeURIComponent(sessionId)}/verify/passkey/options`,
    { method: "POST", body: "{}" });

export const verifyPasskey = (sessionId: string, credential: Record<string, unknown>) =>
  call(`${encodeURIComponent(sessionId)}/verify/passkey`, { method: "POST", body: JSON.stringify({ credential }) });

// v2 network tokens (docs/v2/NETWORK-TOKENS.md): the signed-in shopper's saved cards, paid
// with the passkey each card is bound to.
export interface CheckoutSavedCard {
  id: string;
  brand: string;
  last4: string;
  expiry_month: number;
  expiry_year: number;
  network_token: { last4: string };
  device: string | null;
}

export const getSavedCards = (sessionId: string) =>
  request<{ data: CheckoutSavedCard[]; signed_in: boolean }>(`${encodeURIComponent(sessionId)}/saved-cards`);

export const savedCardOptions = (sessionId: string, savedCard: string) =>
  request<{ options: Record<string, unknown> }>(`${encodeURIComponent(sessionId)}/saved-card/options`,
    { method: "POST", body: JSON.stringify({ saved_card: savedCard }) });

export const payWithSavedCard = (sessionId: string, body: ShownAmount & {
  saved_card: string; credential: Record<string, unknown>; privacy_consent: true; email?: string;
}) => call(`${encodeURIComponent(sessionId)}/saved-card/pay`, { method: "POST", body: JSON.stringify(body) });

// v2 payment links (docs/v2/PAYMENT-LINKS.md): the link's public page. Opening it creates
// nothing; "Continue to payment" makes this shopper's payment and opens the usual checkout.
export interface PaymentLinkPage {
  object: "payment_link";
  merchant: { name: string };
  livemode: boolean;
  name: string;
  description: string | null;
  amount: number;
  currency: string;
  /** False once the shop turned the link off (or the shop is not taking payments). */
  active: boolean;
  /** Only when the checkout sent the shopper back with one of this link's payments. */
  payment?: { reference: string; paid: boolean };
}

const links = jsonClient("/checkout/links");

export const getPaymentLink = (token: string, paymentId?: string | null) =>
  links<PaymentLinkPage>(encodeURIComponent(token)
    + (paymentId ? `?payment_id=${encodeURIComponent(paymentId)}` : ""));

export const startPaymentLink = (token: string) =>
  links<{ session_id: string; checkout_url: string }>(`${encodeURIComponent(token)}/start`,
    { method: "POST", body: "{}" });
