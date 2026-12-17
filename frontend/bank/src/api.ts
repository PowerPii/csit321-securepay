/** Kopi Bank's online-banking API (simulator apps/bank/public_views.py), same origin. */

export type Card = {
  brand: "visa";
  type: "debit";
  last4: string;
  expiry_month: number;
  expiry_year: number;
  number?: string;
  cvc?: string;
};

export type Transaction = {
  reference: string;
  kind:
    | "deposit"
    | "card_payment"
    | "card_refund"
    | "payout"
    | "dispute_credit"
    | "dispute_reversal"
    | "paynow_payment"
    | "paynow_refund"
    | "transfer_out"
    | "transfer_in"
    | "paynow_out"
    | "paynow_in";
  status: "pending" | "posted" | "cancelled";
  amount: number;
  balance_after: number | null;
  description: string;
  created_at: string;
  posted_at: string | null;
  /** v2 chargebacks: approved with the bank's 3-D Secure code (no fraud disputes then). */
  approved_with_code?: boolean;
  /** v2 chargebacks: a posted card payment the holder can still dispute. */
  disputable?: boolean;
};

export type DisputeReason = "fraudulent" | "product_not_received" | "product_unacceptable";

/** A disputed card payment (v2 chargebacks). */
export type Dispute = {
  case_id: string;
  reference: string;
  shop: string;
  reason: DisputeReason;
  details: string;
  amount: number;
  status: "open" | "shop_answered" | "resolved_for_you" | "resolved_for_shop";
  shop_answer: string | null;
  created_at: string;
  closed_at: string | null;
};

/** A text message the bank "sent" to the account holder: a 3-D Secure code (slice 3). */
export type Message = {
  three_ds_id: string;
  from: string;
  sent_at: string;
  code: string;
  status: "pending" | "authenticated" | "failed" | "expired";
  text: string;
  /** The payment can still be approved or declined right here, instead of typing the code. */
  can_approve?: boolean;
  amount?: number;
  merchant_name?: string;
  last4?: string;
};

/** How others pay this account by PayNow: its mobile number or UEN, and its QR. */
export type PayNowCode = {
  proxy_type: "mobile" | "uen";
  proxy: string;
  qr_payload: string;
  /** The QR as an SVG data URI. */
  qr_svg?: string;
};

/** Who an account number belongs to, to confirm before sending money. */
export type Payee = {
  object: "payee";
  account_number: string;
  name: string;
  kind: AccountKind;
};

/** What a scanned PayNow QR (or a typed mobile number or UEN) pays. */
export type Scanned =
  | { object: "scan"; type: "checkout"; request_id: string; paynow: PayNowRequest }
  | {
      object: "scan";
      type: "payee";
      payload: string;
      name: string;
      proxy_type: "mobile" | "uen";
      amount: number | null;
      amount_editable: boolean;
      reference: string | null;
    };

export type AccountKind = "personal" | "business";

export type Account = {
  account_id: string;
  kind?: AccountKind;
  name: string;
  /** A business account's UEN. */
  registration_number?: string | null;
  /** Null until a personal account links a mobile number. */
  paynow?: PayNowCode | null;
  transfer_limit?: { daily: number; left_today: number };
  email: string;
  account_number: string;
  balance: number;
  pending: number;
  available: number;
  card: Card;
  transactions: Transaction[];
  messages: Message[];
  disputes?: Dispute[];
  /** v2 ZK age proofs: whether the bank has your date of birth (never the date itself). */
  birth_date_on_file?: boolean;
};

/** v2 ZK age proofs (docs/v2/ZK-AGE.md): what this page needs to prove "old enough".
 * The birth date and salt stay in this page; only the credential and signature leave it. */
export type AgeWitness = {
  birth: number;
  salt: string;
  credential: string;
  signature: string;
};

/** v2 simulated PayNow (docs/v2/PAYNOW.md): what a shop's checkout QR asks for. */
export type PayNowRequest = {
  object: "paynow_request";
  request_id: string;
  shop: string;
  reference: string;
  amount: number;
  currency: "SGD";
  status: "open" | "paid" | "cancelled" | "expired";
  expires_at: string;
  paid_at: string | null;
  /** True when the signed-in account paid it. */
  paid_by_you: boolean;
};

/** v2 monthly statements: one month of the account as a PDF. */
export type Statement = {
  object: "statement";
  month: string;
  label: string;
  complete: boolean;
  filename: string;
  pdf_url: string;
};

export class BankError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    public param: string | null = null,
  ) {
    super(message);
  }
}

async function call<T>(method: "GET" | "POST", path: string, body?: object): Promise<T> {
  let response: Response;
  // The bank API takes POSTs only as JSON (415 "Send JSON." otherwise), so a POST
  // with nothing to say still sends an empty object.
  const payload = method === "POST" ? (body ?? {}) : body;
  try {
    response = await fetch(`/api/${path}`, {
      method,
      credentials: "same-origin",
      headers: payload ? { "Content-Type": "application/json" } : undefined,
      body: payload ? JSON.stringify(payload) : undefined,
    });
  } catch {
    throw new BankError(0, "offline", "The bank cannot be reached. Check your connection and try again.");
  }
  if (response.status === 204) return undefined as T;
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    const error = data?.error;
    throw new BankError(
      response.status,
      error?.code ?? "unknown",
      error?.message ?? "Something went wrong. Please try again.",
      error?.param ?? null,
    );
  }
  return data as T;
}

export const bank = {
  account: () => call<Account>("GET", "account"),
  signIn: (email: string, password: string) => call<Account>("POST", "login", { email, password }),
  signUp: (details: {
    kind: AccountKind;
    name: string;
    email: string;
    password: string;
    registration_number?: string;
  }) => call<Account>("POST", "signup", details),
  signOut: () => call<void>("POST", "logout"),
  revealCard: (password: string) => call<Card>("POST", "card/reveal", { password }),
  topUp: (amount: number) => call<Account>("POST", "top-up", { amount }),
  dispute: (reference: string, reason: DisputeReason, details: string) =>
    call<Account>("POST", "disputes", { reference, reason, details }),
  setBirthDate: (birthDate: string) => call<Account>("POST", "birth-date", { birth_date: birthDate }),
  ageCredential: () => call<AgeWitness>("POST", "age-credential"),
  paynowRequest: (requestId: string) =>
    call<PayNowRequest>("GET", `paynow/${encodeURIComponent(requestId)}`),
  payNow: (requestId: string) =>
    call<{ paynow: PayNowRequest; account: Account }>("POST", `paynow/${encodeURIComponent(requestId)}/pay`),
  lookUpPayee: (accountNumber: string) => call<Payee>("POST", "payees/lookup", { account_number: accountNumber }),
  transfer: (accountNumber: string, amount: number, note: string) =>
    call<{ transaction: string; account: Account }>("POST", "transfers", {
      account_number: accountNumber,
      amount,
      ...(note ? { note } : {}),
    }),
  setPayNowMobile: (mobile: string | null) => call<Account>("POST", "paynow-mobile", { mobile }),
  scan: (what: { payload: string } | { proxy: string }) => call<Scanned>("POST", "scan", what),
  payCode: (payload: string, amount: number | null, note: string) =>
    call<{ transaction: string; account: Account }>("POST", "paynow-send", {
      payload,
      ...(amount !== null ? { amount } : {}),
      ...(note ? { note } : {}),
    }),
  approvePayment: (threeDsId: string, decision: "approve" | "decline") =>
    call<Account>("POST", `approvals/${encodeURIComponent(threeDsId)}`, { decision }),
  statements: () => call<{ object: "list"; count: number; data: Statement[] }>("GET", "statements"),
  decide: (caseId: string, decision: "shop_is_right" | "keep_dispute") =>
    call<Account>("POST", `disputes/${encodeURIComponent(caseId)}/decide`, { decision }),
};
