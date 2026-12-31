// v2 simple seller view (small-merchant revision, 17 Dec 2026). A shop owner with no IT team
// sees Home, Sales, Payments, Customers, Take payment, Payment links, Balance and payouts, and Disputes; API keys, webhooks
// and issued cards sit under Developers, which they turn on in the sidebar. The pages stay
// reachable by address, so a developer can still be sent a link. The gateway keeps the
// choice per operator (POST /internal/me/developer-tools).
import type { Staff } from "./api/client";

/** Pages a shop owner without a developer does not need, in their menu order. */
export const DEVELOPER_PAGES = ["/api-keys", "/webhooks", "/api-requests", "/cards"];

/** Plainer menu names in the simple view. */
export const SIMPLE_LABELS: Record<string, string> = { "/overview": "Home", "/balance": "Balance and payouts" };

/** An operator who has not turned developer tools on. Older replies without the field keep
 *  the full menu. */
export function isSimpleView(staff: Staff): boolean {
  return staff.role === "merchant_operator" && staff.developer_tools === false;
}

/** Whether a payment in a list can be refunded. The gateway decides; this only offers the
 *  button (refunds in progress and partial captures are checked on the refund screen). */
export function canOfferRefund(p: { status: string; amount: number; refunded_amount: number }): boolean {
  return p.status === "captured" && p.refunded_amount < p.amount;
}
