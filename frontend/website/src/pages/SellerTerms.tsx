import { Link } from "@mui/material";
import { Link as RouterLink } from "react-router-dom";
import { LegalPage, LegalTable, type LegalSection } from "../components/Legal";
import { usePageTitle } from "../components/usePageTitle";
import { HELP_FACTS as F } from "../content/help";

/* Seller terms: the agreement between SecurePay and a seller who takes payments with it.
   Written by the project team for SecurePay itself. The figures are the gateway's
   GATEWAY_RULES (gateway/config/settings.py), the same ones the help centre quotes
   (src/content/help.ts). Change them in both places. */

export const SELLER_TERMS_UPDATED = "18 December 2026";

const to = (path: string, label: string) => (
  <Link component={RouterLink} to={path}>
    {label}
  </Link>
);

const SECTIONS: LegalSection[] = [
  {
    id: "about",
    title: "About these terms",
    body: (
      <>
        <p>
          These terms are the agreement between you, as a seller, and SecurePay when you use SecurePay to take payments: through payment
          links and QR codes, the hosted checkout, the API or the dashboard. They add to our {to("/terms", "terms of use")}, which cover
          everyone who uses SecurePay. Where the two differ, these terms apply to your selling.
        </p>
        <p>
          By signing up as a seller, or by taking a payment, you agree to these terms. If you sign up for a business, you confirm you’re
          allowed to agree for it.
        </p>
      </>
    ),
  },
  {
    id: "account",
    title: "Your seller account",
    body: (
      <>
        <p>
          You sign up with your name, email address and a password, and confirm your email. You can then set up payment links and try
          paying them before you go live. Nothing you do before going live moves money.
        </p>
        <ul>
          <li>Keep your password and two-step codes to yourself, and turn on two-step verification for everyone on your team.</li>
          <li>You’re responsible for what happens under your account, including what your team members do.</li>
          <li>Keep your details up to date, especially your email address and payout account.</li>
          <li>Tell us straight away through the {to("/contact", "Contact page")} if you think someone else has used your account.</li>
        </ul>
      </>
    ),
  },
  {
    id: "going-live",
    title: "Going live",
    body: (
      <>
        <p>Before shoppers can pay you, you send us a go-live request, once. We check it and may ask for more, or refuse it with a reason.</p>
        <LegalTable
          head={["", "Business seller", "Personal seller"]}
          label="What going live needs, for business and personal sellers"
          rows={[
            ["Who you are", "Your business’s UEN", "Confirmed with Singpass. Your Singpass name becomes your seller name"],
            ["Payout account", "A Kopi Bank account in the business’s name", "A Kopi Bank account in the same name as your Singpass record"],
            ["Payments a month", "Up to your account limit", `Up to ${F.personalCap} a calendar month`],
            ["Payout wait", "None beyond the reserve", `${F.personalWaitDays} days for each payment`],
            ["Ways to sell", "Payment links, QR codes, the API and webhooks", "Payment links and QR codes"],
          ]}
        />
        <p>
          One person can hold one personal seller account. A personal seller can move up to a business account by adding a UEN; once
          live, we check the change first.
        </p>
      </>
    ),
  },
  {
    id: "what-you-can-sell",
    title: "What you can sell",
    body: (
      <>
        <p>Use SecurePay only for lawful sales of real goods and services that you provide yourself. Don’t use it to take payments for:</p>
        <ul>
          <li>anything illegal in Singapore, or illegal where your shopper is;</li>
          <li>weapons, drugs, tobacco or vaping products, or alcohol sold without the licences it needs;</li>
          <li>gambling, betting or lotteries;</li>
          <li>adult content or services;</li>
          <li>money transfers, loans, investments, cryptocurrency or gift cards meant to be resold;</li>
          <li>counterfeit goods, or anything that infringes someone else’s rights;</li>
          <li>someone else’s business: you may only take payments for your own sales.</li>
        </ul>
        <p>We may ask what you sell at any time, and stop or reverse payments that break this section.</p>
      </>
    ),
  },
  {
    id: "your-shoppers",
    title: "Your shoppers",
    body: (
      <>
        <ul>
          <li>Describe what you sell honestly, with the full price in Singapore dollars, before the shopper pays.</li>
          <li>Use a seller name shoppers will recognise. It’s what they see at checkout, on receipts and on their statements.</li>
          <li>Deliver what you sold, and give shoppers a way to reach you.</li>
          <li>Have a clear returns and refunds policy, and follow it. Our {to("/refund-policy", "refund policy")} sets the minimum we expect.</li>
          <li>Never ask a shopper for their card details outside the SecurePay payment page.</li>
        </ul>
        <p>
          You’re responsible to your shoppers for what you sell. SecurePay takes the payment for you; we aren’t the seller and aren’t part
          of your agreement with the shopper.
        </p>
      </>
    ),
  },
  {
    id: "fees",
    title: "Fees",
    body: (
      <>
        <LegalTable
          head={["What", "Fee"]}
          label="SecurePay fees"
          rows={[
            ["Each payment you receive", `${F.fee}, taken from the payment before it reaches your balance`],
            ["A payment in a currency other than SGD", `${F.fxFee} of its SGD amount, on top of the payment fee`],
            ["A dispute", `${F.disputeFee}, kept whatever the outcome`],
            ["Refunds, payouts, payment links and the dashboard", "No fee"],
          ]}
        />
        <p>Our fee for a payment isn’t returned when you refund it. We’ll give you at least 30 days’ notice by email before we raise a fee.</p>
      </>
    ),
  },
  {
    id: "payouts",
    title: "Payouts",
    body: (
      <>
        <ul>
          <li>We pay your balance to your Kopi Bank account every day after {F.payoutHour} Singapore time. You can also ask for a payout sooner from your dashboard.</li>
          <li>We send payouts only to a Kopi Bank account in your name, or your business’s name, that we have checked with Kopi Bank.</li>
          <li>We don’t send payouts under {F.payoutMin}.</li>
          <li>
            We hold {F.reserve} of each payment for {F.reserveDays} days as a reserve, to cover refunds and disputes, then add it to your
            balance. Personal sellers also wait {F.personalWaitDays} days before each payment can be paid out.
          </li>
        </ul>
        <p>
          We may hold payouts for longer, or keep a bigger reserve, if we see a high number of disputes or refunds, signs of fraud, or a
          breach of these terms. We’ll tell you why, unless the law stops us.
        </p>
      </>
    ),
  },
  {
    id: "refunds-and-disputes",
    title: "Refunds and disputes",
    body: (
      <>
        <p>
          You can refund all or part of a payment from your dashboard. The refund is taken from your balance and goes back the way the
          shopper paid. If your balance can’t cover a refund or a dispute, you agree to pay us the difference, and we may take it from
          later payments.
        </p>
        <p>
          A shopper can dispute a payment with their bank. The bank takes the amount back from your balance, with the dispute fee. You have{" "}
          {F.disputeDays} days to accept it or challenge it with evidence in your dashboard; if you don’t answer, we accept it for you. The
          shopper’s bank makes the final decision. The {to("/help/disputes", "help article on disputes")} explains each step.
        </p>
      </>
    ),
  },
  {
    id: "fraud-checks",
    title: "Fraud checks",
    body: (
      <p>
        We check every payment for fraud before it goes ahead. We may ask a shopper to confirm a payment with a code, or block it, and we
        won’t always say why, because that would help fraudsters. A payment we approve can still be disputed later.
      </p>
    ),
  },
  {
    id: "data",
    title: "Shoppers’ data",
    body: (
      <>
        <p>
          You’ll see your shoppers’ email addresses, what they bought and how the payment went. Use them only to fulfil the order, give
          refunds and support, and keep the records the law needs, and keep them safe. Don’t use them for marketing unless the shopper has
          agreed to it.
        </p>
        <p>
          We never show you a shopper’s full card number. Our {to("/privacy", "privacy policy")} explains how we handle personal data, yours
          and your shoppers’.
        </p>
      </>
    ),
  },
  {
    id: "suspension",
    title: "Suspending or closing an account",
    body: (
      <>
        <p>
          You can stop selling and close your account at any time by contacting us. We pay out what’s left of your balance once the
          reserve and any open disputes have cleared.
        </p>
        <p>
          We may suspend your account, turn off your payment links or stop payouts if you break these terms, if we suspect fraud, if
          we’re required to by law, or if your account puts shoppers or SecurePay at risk. Where we can, we’ll tell you first and give you
          a chance to put it right.
        </p>
      </>
    ),
  },
  {
    id: "liability",
    title: "Our responsibility",
    body: (
      <p>
        We work to keep SecurePay running and your money safe, and the {to("/status", "status page")} shows how each part of the service is
        doing. We aren’t responsible for losses we couldn’t reasonably foresee or prevent, or for your sales to your shoppers. Nothing in
        these terms limits rights you have under Singapore law that can’t be limited.
      </p>
    ),
  },
  {
    id: "changes",
    title: "Changes, law and contact",
    body: (
      <>
        <p>
          We may change these terms. For a change that affects you, we email you at least 30 days before it takes effect, and you can close
          your account before then. These terms are governed by the laws of Singapore.
        </p>
        <p>Questions about these terms go to us through the {to("/contact", "Contact page")}.</p>
      </>
    ),
  },
];

export default function SellerTerms() {
  usePageTitle("Seller terms");
  return (
    <LegalPage
      overline="Seller terms"
      title="Seller terms"
      lead="What you can expect from SecurePay when you take payments with it, and what we ask of you in return."
      updated={SELLER_TERMS_UPDATED}
      notice={
        <>
          <strong>SecurePay is a student project.</strong> These are the terms the project team wrote for SecurePay as a product. While it
          is a university project, no real money moves and no one can take real payments, so they describe how the service works rather than
          a contract you can rely on.
        </>
      }
      sections={SECTIONS}
    />
  );
}
