import { Link } from "@mui/material";
import { Link as RouterLink } from "react-router-dom";
import { LegalPage, LegalTable, type LegalSection } from "../components/Legal";
import { usePageTitle } from "../components/usePageTitle";
import { HELP_FACTS as F } from "../content/help";

/* Refund policy: who decides a refund, how one reaches the shopper, what sellers must offer,
   and SecurePay's own fees. Facts follow gateway/apps/refunds, apps/ledger/posting.py
   (fees stay with SecurePay on a refund), docs/v2/PAYNOW.md (Scan and Pay refunds) and
   docs/v2/CHARGEBACKS.md (disputes). */

export const REFUND_POLICY_UPDATED = "18 December 2026";

const to = (path: string, label: string) => (
  <Link component={RouterLink} to={path}>
    {label}
  </Link>
);

const SECTIONS: LegalSection[] = [
  {
    id: "who-decides",
    title: "Who decides a refund",
    body: (
      <>
        <p>
          When you pay a shop through SecurePay, the shop is the seller: it decides whether to give a refund, under its own returns policy
          and the law. SecurePay takes the payment for the shop and carries the refund back to you when the shop sends one.
        </p>
        <p>
          Your rights under Singapore law, such as the Consumer Protection (Fair Trading) Act, are against the seller, and nothing in this
          policy takes them away.
        </p>
      </>
    ),
  },
  {
    id: "asking",
    title: "Asking for a refund",
    body: (
      <>
        <p>Ask the shop first, with your payment reference (it starts with SP- and is on your receipt). If the shop doesn’t answer within 7 days:</p>
        <ul>
          <li>{to("/contact", "Contact us")} with your payment reference. We pass your request to the shop and ask it to reply to you.</li>
          <li>
            If you paid by card, you can also dispute the payment with your bank within {F.shopperDisputeDays} days of it leaving your
            account. See {to("/help/shopper-refunds", "Getting a refund")}.
          </li>
        </ul>
        <p>We can’t refund a payment ourselves on the shop’s behalf, except where this policy says so below.</p>
      </>
    ),
  },
  {
    id: "how-refunds-arrive",
    title: "How a refund reaches you",
    body: (
      <>
        <LegalTable
          head={["You paid with", "The refund goes to"]}
          label="Where refunds go"
          rows={[
            ["A card", "The same card"],
            ["Scan and Pay", "The Kopi Bank account you paid from"],
          ]}
        />
        <ul>
          <li>A shop can refund the whole payment or part of it, and more than once, up to what you paid.</li>
          <li>We email you a refund receipt with a reference that starts with RF-, and your payment’s status changes to Refunded or Partly refunded.</li>
          <li>Kopi Bank shows a refund on your statement as soon as the shop sends it.</li>
          <li>We never refund to a different card or account, or in cash.</li>
        </ul>
      </>
    ),
  },
  {
    id: "never-charged",
    title: "When you’re never charged",
    body: (
      <>
        <p>Some payments end without taking your money. You don’t need a refund for these:</p>
        <ul>
          <li>
            A card payment the shop hasn’t taken yet: your bank sets the money aside. If the shop cancels it, or doesn’t take it within{" "}
            {F.holdDays} days, the bank lets go of it.
          </li>
          <li>A payment that was declined, blocked by our fraud checks or not completed.</li>
          <li>A Scan and Pay payment that couldn’t go ahead after you paid, for example because the checkout had ended. We send the money back automatically.</li>
          <li>A payment page that said “please don’t pay again”: your first payment finishes on its own, and you won’t be charged twice.</li>
        </ul>
      </>
    ),
  },
  {
    id: "what-sellers-must-do",
    title: "What we ask of sellers",
    body: (
      <>
        <p>Every seller who uses SecurePay agrees, in our {to("/seller-terms", "seller terms")}, to:</p>
        <ul>
          <li>tell shoppers its returns and refunds policy before they pay;</li>
          <li>refund a payment in full when it can’t deliver what was paid for;</li>
          <li>answer refund requests promptly, and refund through SecurePay rather than by another method.</li>
        </ul>
        <p>
          If a seller doesn’t, we may refund the shopper from the seller’s SecurePay balance, hold the seller’s payouts or close the
          account.
        </p>
      </>
    ),
  },
  {
    id: "sellers-and-fees",
    title: "For sellers: refunds and fees",
    body: (
      <>
        <ul>
          <li>A refund comes out of your SecurePay balance. If the balance is too low, it waits until it isn’t.</li>
          <li>Our fee for the original payment ({F.fee}) isn’t returned on a refund. A refund itself costs nothing.</li>
          <li>
            A dispute costs {F.disputeFee}, kept whatever the outcome. Refunding a shopper who asks is usually cheaper than a dispute.
          </li>
        </ul>
        <p>{to("/help/refunds", "Refund a payment")} shows how to do it in the dashboard.</p>
      </>
    ),
  },
  {
    id: "our-fees",
    title: "Refunds of SecurePay’s own fees",
    body: (
      <p>
        If we charge a fee by mistake, for example twice for the same payment, we put it back in your balance once we find it or you tell
        us. Fees for payments that went through as intended aren’t refunded.
      </p>
    ),
  },
  {
    id: "changes",
    title: "Changes and contact",
    body: (
      <p>
        We may update this policy and will change the date at the top when we do. A change never affects a refund already asked for.
        Questions go to us through the {to("/contact", "Contact page")}.
      </p>
    ),
  },
];

export default function RefundPolicy() {
  usePageTitle("Refund policy");
  return (
    <LegalPage
      overline="Refund policy"
      title="Refund policy"
      lead="How refunds work when you pay a shop through SecurePay, and what we ask of the sellers who use it."
      updated={REFUND_POLICY_UPDATED}
      notice={
        <>
          <strong>SecurePay is a student project.</strong> The project team wrote this policy for SecurePay as a product. While it is a
          university project, no real money moves, so nothing here is a promise to refund real money.
        </>
      }
      sections={SECTIONS}
    />
  );
}
