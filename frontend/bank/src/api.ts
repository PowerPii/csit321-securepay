/** SecurePay Bank's online-banking API (simulator apps/bank/public_views.py), same origin. */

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
  kind: "deposit" | "card_payment" | "card_refund" | "payout";
  status: "pending" | "posted" | "cancelled";
  amount: number;
  balance_after: number | null;
  description: string;
  created_at: string;
  posted_at: string | null;
};

/** A text message the bank "sent" to the account holder: a 3-D Secure code (slice 3). */
export type Message = {
  three_ds_id: string;
  from: string;
  sent_at: string;
  code: string;
  status: "pending" | "authenticated" | "failed" | "expired";
  text: string;
};

export type Account = {
  account_id: string;
  name: string;
  email: string;
  account_number: string;
  balance: number;
  pending: number;
  available: number;
  card: Card;
  transactions: Transaction[];
  messages: Message[];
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
  try {
    response = await fetch(`/api/${path}`, {
      method,
      credentials: "same-origin",
      headers: body ? { "Content-Type": "application/json" } : undefined,
      body: body ? JSON.stringify(body) : undefined,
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
  signUp: (name: string, email: string, password: string) =>
    call<Account>("POST", "signup", { name, email, password }),
  signOut: () => call<void>("POST", "logout"),
  revealCard: (password: string) => call<Card>("POST", "card/reveal", { password }),
  topUp: (amount: number) => call<Account>("POST", "top-up", { amount }),
};
