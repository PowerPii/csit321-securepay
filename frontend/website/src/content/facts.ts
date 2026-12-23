/**
 * SecurePay's own figures, in one place for the help centre, the pricing page, the seller
 * terms and the home page.
 *
 * They are the gateway's GATEWAY_RULES (gateway/config/settings.py): FEE_PERCENT_BPS 290,
 * FEE_FIXED_CENTS 30, FX_FEE_BPS 100, RESERVE_BPS 1000, RESERVE_HOLD_DAYS 7,
 * AUTO_PAYOUT_HOUR_SGT 9, PAYOUT_MIN_CENTS 100, PERSONAL_SELLER_MONTHLY_CAP_CENTS 200_000,
 * PAYOUT_WAIT_DAYS personal 7, DISPUTE_FEE_CENTS 1500, DISPUTE_RESPONSE_DAYS 7,
 * MIN_AMOUNT_CENTS and MAX_AMOUNT_CENTS, and the v2 docs (docs/v2/LEDGER.md, FX.md,
 * SIGN-UP.md, CHARGEBACKS.md). Change them there first, then here.
 */

const FEE_PERCENT = 2.9;
const FEE_FIXED = 0.3;

export const HELP_FACTS = {
  fee: `${FEE_PERCENT}% + S$${FEE_FIXED.toFixed(2)}`,
  /** The payment fee as numbers, for the pricing page's calculator. */
  feePercent: FEE_PERCENT,
  feeFixed: FEE_FIXED,
  fxFee: "1%",
  reserve: "10%",
  reserveDays: 7,
  payoutHour: "9 am",
  payoutMin: "S$1.00",
  personalCap: "S$2,000",
  personalWaitDays: 7,
  disputeFee: "S$15",
  disputeDays: 7,
  shopperDisputeDays: 120,
  holdDays: 7,
  minAmount: "S$0.50",
  maxAmount: "S$10,000",
  codeMinutes: 10,
};
