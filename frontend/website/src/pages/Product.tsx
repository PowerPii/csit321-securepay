import { Box, Button, Card, CardContent, Stack, Typography } from "@mui/material";
import Grid from "@mui/material/Grid2";
import CheckCircleRoundedIcon from "@mui/icons-material/CheckCircleRounded";
import { Link as RouterLink } from "react-router-dom";
import type { ReactNode } from "react";
import { CtaBand } from "../components/CtaBand";
import { PageHero, Section, SectionHeading } from "../components/Section";
import { StatusChip } from "../components/StatusChip";
import { usePageMeta } from "../components/usePageTitle";
import { HELP_FACTS as F } from "../content/facts";
import { MEASURED, RULES, SCREENS } from "../content/site";
import { Screenshot } from "../components/Screenshot";
import { brand, fonts } from "../theme";

type Feature = {
  id: string;
  overline: string;
  title: string;
  lead: string;
  points: string[];
  facts: { k: string; v: string }[];
  visual?: ReactNode;
  shot?: { shot: (typeof SCREENS)[keyof typeof SCREENS]; caption: string };
};

/** v2 small-merchant revision: ways to get paid with no code (docs/v2/PAYMENT-LINKS.md,
 *  PAYNOW.md, LEDGER.md, STATEMENTS.md, SIMPLE-VIEW.md, SIGN-UP.md). */
const SELLER_FEATURES: Feature[] = [
  {
    id: "links",
    overline: "Payment links",
    title: "Payment links and QR codes, no code needed",
    lead: "A shop owner makes a link for an item and a price in the dashboard, then shares the link or its QR code on WhatsApp, Instagram or a printed card at the stall.",
    points: [
      "A link has an item name, a price in SGD and an optional description.",
      "One link can be paid many times: every shopper who opens it pays separately.",
      "Shoppers pay on the same hosted checkout as an API payment, by card or PayNow, with the same fraud screening.",
      "SecurePay takes the money for the shop as soon as a link payment is approved, because the shop has no server to do it.",
      "The Payment links page shows how many times each link was paid. A link can be turned off and on again, and is never deleted.",
    ],
    facts: [
      { k: "Price", v: `${RULES.minAmount} – ${RULES.maxAmount}` },
      { k: "Item name", v: "Up to 100 characters" },
      { k: "Code to write", v: "None" },
    ],
  },
  {
    id: "paynow",
    overline: "PayNow",
    title: "PayNow with Scan and Pay",
    lead: "At checkout the shopper picks PayNow and gets a QR code. They scan it with Scan and Pay in the Kopi Bank app, check the shop and the amount, and pay from their account.",
    points: [
      "The checkout shows only the QR code, with an Open Kopi Bank link for a shopper paying on the phone they bank on.",
      "The QR holds the exact amount and the payment's reference, so the shopper can't change either.",
      "The checkout sees the payment within seconds. Screening runs once the bank says paid; a stopped payment is sent back to the shopper automatically.",
      "Refunds go back to the shopper's Kopi Bank account by PayNow.",
      "Simulated inside our Kopi Bank sandbox: nothing talks to the real PayNow, and no official PayNow artwork is used.",
    ],
    facts: [
      { k: "Currency", v: "SGD" },
      { k: "Shopper pays from", v: "A Kopi Bank account" },
      { k: "Fee", v: `${F.fee}, as for a card` },
    ],
  },
  {
    id: "payouts",
    overline: "Payouts",
    title: "Paid to Kopi Bank every morning, with monthly statements",
    lead: "Once a day the worker pays each seller's available balance to their Kopi Bank account, so a shop owner never has to remember to press Pay out.",
    points: [
      "Payouts go only to a Kopi Bank account in the seller's or the business's name, which SecurePay checks with the bank first.",
      "A seller can still press Pay out on the Balance page for their money sooner.",
      "A “You got paid” email goes to the seller for every payment, with the fee and what was held back.",
      "A PDF statement for each calendar month: opening balance, payments, refunds, disputes, fees, reserve, payouts and closing balance, then every entry.",
      "A daily settlement file lists every movement on the account.",
    ],
    facts: [
      { k: "Automatic payout", v: `Daily after ${F.payoutHour} SGT` },
      { k: "Smallest payout", v: F.payoutMin },
      { k: "Reserve", v: `${F.reserve} for ${F.reserveDays} days` },
      { k: "Statements", v: "Monthly PDF, up to 24 months" },
    ],
  },
  {
    id: "simple-view",
    overline: "Simple view",
    title: "A simple view for shops, and selling without a UEN",
    lead: "A new seller's dashboard starts simple: Home, Payment links, Payments, Balance and payouts, and Disputes. API keys, webhooks and issued cards appear when they turn on Developer tools.",
    points: [
      "Home shows a getting-started checklist until the seller hides it: confirm the email, make a link, pay it once, share it, go live.",
      "Every paid payment on Home and in the payments list has a Refund button.",
      "The Disputes page explains each reason in plain words, suggests the proof that helps, and counts the days left to answer.",
      "Personal sellers go live with Singpass instead of a UEN (simulated in this project) and sell with links and QR codes.",
      "A personal seller can move up to a business by adding a UEN, and keeps every payment, link and balance.",
    ],
    facts: [
      { k: "Personal seller cap", v: `${F.personalCap} a month` },
      { k: "Personal payout wait", v: `${F.personalWaitDays} days` },
      { k: "Time to answer a dispute", v: `${F.disputeDays} days` },
      { k: "Dispute fee", v: F.disputeFee },
    ],
  },
];

const FEATURES: Feature[] = [
  ...SELLER_FEATURES,
  {
    id: "checkout",
    overline: "Hosted checkout",
    title: "A hosted payment page",
    lead: "The store sends the customer to a SecurePay link. The page shows the order, takes the card, runs screening and sends the customer back to the store with the result.",
    points: [
      "Amount, currency and merchant are fixed when you create the payment. Checkout cannot change them.",
      "Optional line items appear on the page as the order summary, and must add up to the amount.",
      "Separate result pages for approved, declined, blocked and “we’re still checking”.",
      "Each payment gets a short reference such as SP-RTZG-FKQE, shown on the emailed receipt and the PDF receipt.",
      "Guests can check a payment later with the reference, their email and a one-time code.",
      "Strict Content Security Policy and no third-party scripts on the payment page.",
    ],
    facts: [
      { k: "Currencies", v: "SGD and 7 more, paid out in SGD" },
      { k: "Amount range", v: `${RULES.minAmount} – ${RULES.maxAmount}` },
      { k: "Checkout link lifetime", v: RULES.checkoutTtl },
    ],
    shot: { shot: SCREENS.checkout, caption: "The checkout page for an order from the Volt & Co. demo store." },
  },
  {
    id: "vault",
    overline: "Card vault",
    title: "Card numbers are deleted after the payment is submitted",
    lead: "Card details are swapped for a token as soon as they are entered, encrypted with AES-256-GCM in a separate vault database, and deleted once the payment is sent to the bank.",
    points: [
      "The store only ever sees a token, the card brand and the last four digits.",
      "The vault has its own database and encryption key, apart from the payments database.",
      "A keyed fingerprint lets screening recognise a card it has seen before without storing the number.",
      "The API rejects any request that looks like it contains a card number (card_data_not_allowed), and does not log it.",
    ],
    facts: [
      { k: "Stored after submit", v: "Nothing" },
      { k: "Visible to merchant", v: "Token, brand, last 4" },
      { k: "Card numbers in logs", v: "Never" },
    ],
  },
  {
    id: "fraud",
    overline: "Fraud screening",
    title: "Rules, then a model, then a policy, on every payment",
    lead: "Screening runs after the card is tokenised and before the bank is asked. Each decision is saved with the rules that fired, the model score and the policy version, so an analyst can see why it was made.",
    points: [
      "Deterministic rules for blocklisted cards, bursts of attempts and amount limits.",
      `A HistGradientBoosting model, trained on the public IEEE-CIS dataset, scores the payment and the card’s recent activity. It reached ROC-AUC ${MEASURED.modelRocAuc} on held-out data.`,
      "A versioned policy maps the score to allow, verify or block.",
      "Verify sends a 6-digit code by email, valid for 10 minutes. Three wrong codes block the payment.",
      "If screening is unavailable, the payment is blocked rather than waved through.",
      "Blocked and verified payments go to a review queue, where an analyst records a finding.",
    ],
    facts: [
      { k: "Screening, measured", v: `p95 ${MEASURED.screeningP95}` },
      { k: "Screening target", v: `p95 ≤ ${RULES.screeningP95}` },
      { k: "Timeout", v: `${RULES.screeningTimeout}, then block` },
      { k: "Verification code", v: `${RULES.verificationCodeDigits} digits, ${RULES.verificationCodeTtl}` },
    ],
    shot: { shot: SCREENS.verify, caption: "A payment the policy marked as verify: the customer is asked for the emailed code." },
    visual: (
      <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap>
        <StatusChip tone="allow">allow</StatusChip>
        <StatusChip tone="verify">verify</StatusChip>
        <StatusChip tone="block">block</StatusChip>
      </Stack>
    ),
  },
  {
    id: "webhooks",
    overline: "Webhooks",
    title: "Signed webhooks, retried for 72 hours",
    lead: "A status change and its webhook event are saved in the same database transaction. If one is saved, so is the other, and no event goes out for a change that was rolled back.",
    points: [
      "Signed with HMAC-SHA256 over the timestamp and raw body: SecurePay-Signature: t=…,v1=….",
      "Delivered only to HTTPS addresses an administrator approved, checked against private networks before every attempt.",
      "Retried with growing delays for 72 hours: 14 attempts in all, then kept as undelivered on the dashboard.",
      "A sequence number on every event, so you can ignore stale ones and spot gaps.",
      "Fifteen event types, from payment.verification_required to dispute.closed.",
    ],
    facts: [
      { k: "Retry window", v: RULES.webhookRetryWindow },
      { k: "Attempts", v: String(RULES.webhookAttempts) },
      { k: "Replay tolerance", v: RULES.webhookTolerance },
    ],
  },
  {
    id: "reliability",
    overline: "Safe retries",
    title: "No double charge when a bank reply is lost",
    lead: "Each bank operation gets an ID that is saved before the request is sent. If no reply comes back, a worker asks the bank about that same ID later instead of sending the payment again.",
    points: [
      "Idempotency-Key on every POST: the same request returns the stored reply, a different request with the same key is refused.",
      "Payments the bank didn’t answer are marked unresolved, not failed, and a worker checks them with the original operation ID.",
      "Refunds reserve their amount under a row lock, so two refunds at once can never exceed what was captured.",
      "Uncaptured authorisations are cancelled automatically after 7 days.",
    ],
    facts: [
      { k: "Idempotency window", v: RULES.idempotencyWindow },
      { k: "Authorisation hold", v: RULES.authHold },
      { k: "Rate limit", v: "100 / min per key" },
    ],
  },
  {
    id: "dashboard",
    overline: "Staff dashboard",
    title: "One dashboard for operators, analysts and administrators",
    lead: "All three roles sign in to the same dashboard. Each role sees only its own pages, and a merchant operator sees only that merchant's payments.",
    points: [
      "Payments list with filters, and a detail view with the full timeline and the fraud decision.",
      "Capture, cancel and full or partial refunds, with every action written to the audit log.",
      "For analysts: a review queue, alerts, reports, history search, a block list and editable fraud rules.",
      "For administrators: go-live checks, staff accounts, gateway limits and integrity checks.",
      "Password plus TOTP for every staff account, and a 15-minute lockout after 5 failed sign-ins.",
    ],
    facts: [
      { k: "Sign-in", v: "Password + TOTP" },
      { k: "Lockout", v: "5 tries, 15 min" },
      { k: "Audit", v: "Every state change" },
    ],
    shot: { shot: SCREENS.fraudReview, caption: "An analyst’s review queue with one case open." },
  },
];

const ALSO = [
  { title: "Customer accounts", text: "Customers can sign up to see their payment history, reset a password and view the personal data held about them." },
  { title: "Guest status check", text: "Guests look up a payment with its reference, their email and a one-time code, and can download a PDF receipt." },
  { title: "Fraud rules and reports", text: "Analysts edit rules without a deploy, with each version kept. Reports export to CSV, and new alerts show on the dashboard within seconds." },
  { title: "Integrity checks", text: "A worker re-checks payment hashes and seals the audit log in a chain, so an edited row shows up." },
  { title: "Sign-up in minutes", text: "A seller signs up with a name, email and password and is in test mode once the email is confirmed. Going live takes a Kopi Bank account, a UEN or Singpass, and one check." },
  { title: "Webhook delivery log", text: "Merchants see every webhook attempt with its status code and timing, and can resend an event that was not delivered." },
  { title: "“Why was this blocked?”", text: "Analysts see the rules that fired and the features that pushed the model score up or down for each decision." },
  { title: "Real email delivery", text: "Receipts, verification codes and password resets go to real inboxes through Resend, which reports back when a message is delivered or bounces." },
  { title: "Public status page", text: "Each part of the system is checked every 5 minutes, and the page shows the result with simple payment measures." },
  { title: "Node.js SDK", text: "The securepaysg package on npm wraps the API with types, safe retries and webhook signature checks." },
  { title: "Fraud insights", text: "Charts of screening decisions over time and of model scores, for analysts and administrators." },
  { title: "Backups and recovery", text: "Daily backups hold no card data, a weekly check restores the newest one, and a rollback script returns to the last good version." },
];

export default function Product() {
  usePageMeta(
    "Product",
    "What SecurePay does: payment links and QR codes, PayNow with Scan and Pay, daily payouts to Kopi Bank with monthly statements, a simple seller view, and the hosted checkout, card vault, fraud screening and webhooks underneath.",
  );
  return (
    <>
      <PageHero
        overline="Product"
        title="What SecurePay does"
        lead="Ways for a shop to get paid without writing code, then the six core parts underneath: a hosted checkout, a card vault, fraud screening, webhooks, safe retries and a staff dashboard. Each section lists the actual rules and limits we built."
      >
        <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap sx={{ mt: 4 }}>
          {FEATURES.map((f) => (
            <Button key={f.id} href={`#${f.id}`} size="small" sx={{ color: brand.navy, bgcolor: "#fff", border: `1px solid ${brand.line}`, px: 2 }}>
              {f.overline}
            </Button>
          ))}
        </Stack>
      </PageHero>

      {FEATURES.map((f, i) => (
        <Section key={f.id} id={f.id} tone={i % 2 ? "white" : "paper"}>
          <Grid container spacing={{ xs: 5, md: 8 }}>
            <Grid size={{ xs: 12, md: 7 }}>
              <SectionHeading overline={f.overline} title={f.title} lead={f.lead} />
              <Stack spacing={1.75}>
                {f.points.map((p) => (
                  <Box key={p} sx={{ display: "flex", gap: 1.5 }}>
                    <CheckCircleRoundedIcon sx={{ color: brand.allow, fontSize: 20, mt: "3px" }} />
                    <Typography sx={{ color: "text.secondary", lineHeight: 1.6 }}>{p}</Typography>
                  </Box>
                ))}
              </Stack>
            </Grid>
            <Grid size={{ xs: 12, md: 5 }}>
              <Box sx={{ position: { md: "sticky" }, top: 100 }}>
                <Card sx={{ bgcolor: i % 2 ? brand.slate : "#fff" }}>
                  <CardContent sx={{ p: 3.5 }}>
                    <Typography sx={{ fontWeight: 600, fontSize: 14, color: "text.secondary", mb: 2 }}>At a glance</Typography>
                    {f.facts.map((x, k) => (
                      <Box key={x.k} sx={{ display: "flex", justifyContent: "space-between", gap: 2, py: 1.5, borderTop: k ? `1px solid ${brand.line}` : "none" }}>
                        <Typography sx={{ color: "text.secondary" }}>{x.k}</Typography>
                        <Typography sx={{ fontWeight: 600, textAlign: "right" }}>{x.v}</Typography>
                      </Box>
                    ))}
                    {f.visual && <Box sx={{ mt: 2 }}>{f.visual}</Box>}
                  </CardContent>
                </Card>
                {f.shot && (
                  <Box sx={{ mt: 3 }}>
                    <Screenshot shot={f.shot.shot} caption={f.shot.caption} />
                  </Box>
                )}
              </Box>
            </Grid>
          </Grid>
        </Section>
      ))}

      <Section tone="dark">
        <SectionHeading dark overline="Also built" title="Beyond the core payment path" lead="These came after the six core parts, and are all running on the demo server." />
        <Grid container spacing={2}>
          {ALSO.map((l) => (
            <Grid key={l.title} size={{ xs: 12, sm: 6, md: 3 }}>
              <Box sx={{ height: "100%", p: 3, borderRadius: 4, border: "1px solid rgba(255,255,255,0.14)", bgcolor: "rgba(255,255,255,0.04)" }}>
                <Typography variant="h6" component="h3" sx={{ mb: 1 }}>
                  {l.title}
                </Typography>
                <Typography sx={{ color: "rgba(255,255,255,0.65)", fontSize: 15, lineHeight: 1.6 }}>{l.text}</Typography>
              </Box>
            </Grid>
          ))}
        </Grid>
        <Button component={RouterLink} to="/about" sx={{ color: "#fff", mt: 4, px: 0 }}>
          About the project and its timeline →
        </Button>
      </Section>

      <CtaBand />
    </>
  );
}
