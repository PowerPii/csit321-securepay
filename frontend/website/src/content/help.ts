/**
 * Help centre articles (www /help), in plain words for sellers and shoppers.
 *
 * The figures come from the gateway's GATEWAY_RULES (gateway/config/settings.py) and the v2
 * docs: payment links (docs/v2/PAYMENT-LINKS.md), sign-up, personal sellers and going live
 * (SIGN-UP.md), payouts (LEDGER.md, BANK.md), Scan and Pay (PAYNOW.md), disputes
 * (CHARGEBACKS.md, SIMPLE-VIEW.md). Change them there first, then here.
 *
 * Text may hold links written as [label](/path) or [label](https://...).
 * A new article's address also goes in public/sitemap.xml.
 */

import { HELP_FACTS } from "./facts";
import { REGISTER_URL } from "./site";

export type HelpAudience = "sellers" | "shoppers";

export type HelpBlock =
  | { kind: "p"; text: string }
  | { kind: "h"; text: string }
  | { kind: "list"; items: string[] }
  | { kind: "steps"; items: string[] }
  | { kind: "note"; text: string };

export interface HelpArticle {
  slug: string;
  audience: HelpAudience;
  title: string;
  summary: string;
  body: HelpBlock[];
  related?: string[];
}

/** The figures the articles quote live in ./facts, shared with the pricing page and the seller
 *  terms so they stay in step with the gateway. */
export { HELP_FACTS } from "./facts";

const F = HELP_FACTS;

export const HELP_ARTICLES: HelpArticle[] = [
  // --- Sellers ---------------------------------------------------------------------------
  {
    slug: "getting-started",
    audience: "sellers",
    title: "Get started with SecurePay",
    summary: "Sign up with your name and email, make your first payment link, and go live when you're ready.",
    body: [
      { kind: "p", text: "You don't need a website or a developer to take payments with SecurePay. Most sellers are set up in a few minutes." },
      { kind: "steps", items: [
        `[Sign up](${REGISTER_URL}) with your name, email address and a password, then open the link we email you to confirm your address.`,
        "Make a payment link for something you sell: an item name and a price. See [Take payments with a link or QR code](/help/payment-links).",
        "Pay your link once yourself to see what your shoppers will see. Nothing you do before going live moves real money.",
        "Share the link or its QR code with your shoppers.",
        "Go live: tell us where to send your money and who you are. We check it once, and then shoppers can pay you.",
      ] },
      { kind: "p", text: "The Home page of your dashboard (called Overview once you turn on Developer tools) shows these steps as a checklist, ticking each one off as you go. You can hide it once you're done." },
      { kind: "h", text: "Business or personal seller?" },
      { kind: "p", text: "If you have a registered business, add its UEN when you go live. If you sell from home without one, for example as a baker, crafter or tutor, you can still sell as a personal seller, with a few limits. See [Selling without a registered business](/help/personal-sellers)." },
      { kind: "h", text: "What going live needs" },
      { kind: "list", items: [
        "Your Kopi Bank account for payouts: the name on the account and its number. We check with Kopi Bank that the account is yours.",
        "A business: its UEN. A personal seller: confirming who you are with Singpass instead.",
        "Optionally, your website or social media page, so we can see what you sell.",
      ] },
      { kind: "p", text: "We usually check a go-live request within one working day and email you when you're live. If we can't approve it, the email says why, and you can fix it and send it again." },
    ],
    related: ["payment-links", "getting-paid", "personal-sellers"],
  },
  {
    slug: "payment-links",
    audience: "sellers",
    title: "Take payments with a link or QR code",
    summary: "Make a link for an item and a price, then share it on WhatsApp, Instagram or a printed card at your stall.",
    body: [
      { kind: "p", text: "A payment link is a page where a shopper pays you a set price for one item. You can share the link itself, or its QR code for shoppers in person." },
      { kind: "h", text: "Make a link" },
      { kind: "steps", items: [
        "In your dashboard, open Payment links and choose New payment link.",
        `Enter the item name (up to 100 characters), the price in SGD (${F.minAmount} to ${F.maxAmount}) and, if you like, a short description.`,
        "Copy the link, or download the QR code to print or post.",
      ] },
      { kind: "h", text: "How shoppers pay" },
      { kind: "p", text: "The shopper opens the link, sees your name, the item and the price, and pays by card or by PayNow, scanning a QR code with Scan and Pay in the Kopi Bank app. Every payment on a link is checked for fraud, just like any other payment. After paying, the shopper sees a thank-you page and gets a receipt by email." },
      { kind: "p", text: "One link can be paid many times: every shopper who opens it pays separately. A shopper who wants two of something pays twice, or you can make a link for the bundle." },
      { kind: "h", text: "After a payment" },
      { kind: "list", items: [
        "We take the money for you straight away, so there's nothing for you to do after a link payment.",
        "We email you each time you get paid.",
        "The Payment links page shows how many times each link has been paid.",
      ] },
      { kind: "h", text: "Stop taking payments on a link" },
      { kind: "p", text: "Turn the link off on the Payment links page. Anyone who opens it then sees that you aren't taking payments on it. You can turn it back on at any time. Links are never deleted, so their payments keep their history." },
    ],
    related: ["getting-paid", "refunds", "scan-and-pay"],
  },
  {
    slug: "take-payment",
    audience: "sellers",
    title: "Take a payment in person",
    summary: "Use your phone as a till: type an amount, show the QR code, and wait for the screen to say Paid.",
    body: [
      { kind: "p", text: "Take payment is for a shopper standing in front of you. There's nothing to set up and no card machine: you need a phone, tablet or computer signed in to your dashboard." },
      { kind: "h", text: "Take a payment" },
      { kind: "steps", items: [
        "In your dashboard, open Take payment.",
        `Type the amount (${F.minAmount} to ${F.maxAmount}). If you like, add what it's for, so it shows on the shopper's receipt.`,
        "Choose Show QR code, and ask the shopper to scan it with their phone camera. They pay by card or PayNow.",
        "Wait until your own screen says Paid, then hand over the order.",
      ] },
      { kind: "p", text: "Trust your screen, not the shopper's. A picture of a paid page is easy to fake." },
      { kind: "h", text: "One code, one payment" },
      { kind: "p", text: "Each code can be paid once, so nobody pays twice. It stops working after 15 minutes. If a card is declined, the shopper can scan the same code again." },
      { kind: "h", text: "Cancel or refund" },
      { kind: "p", text: "Choose Cancel sale if the shopper changes their mind. Once the payment is with the bank it can't be cancelled, but you can refund it when it's paid." },
      { kind: "p", text: "To print a code that many shoppers can pay, make a [payment link](/help/payment-links) instead." },
    ],
    related: ["payment-links", "refunds", "getting-paid"],
  },
  {
    slug: "getting-paid",
    audience: "sellers",
    title: "When you get paid",
    summary: "Payouts go to your Kopi Bank account every morning. Here's what we keep back, and for how long.",
    body: [
      { kind: "p", text: "Every day after " + F.payoutHour + " Singapore time we send the money you can be paid to your Kopi Bank account. You don't need to do anything. If you'd like your money sooner, choose Pay out on the Balance page (Balance and payouts in the simple menu)." },
      { kind: "h", text: "How much you receive" },
      { kind: "list", items: [
        `Our fee is ${F.fee} for each payment you receive. It comes off before the money reaches your balance.`,
        `We hold ${F.reserve} of each payment for ${F.reserveDays} days, in case a shopper disputes it. After that it joins your balance and is paid out as usual.`,
        `We don't send payouts under ${F.payoutMin}. They wait for the next day's payout.`,
      ] },
      { kind: "h", text: "Personal sellers wait a little longer" },
      { kind: "p", text: `If you sell as a personal seller, the money from each payment waits ${F.personalWaitDays} days before it can be paid out. This protects you and your shoppers while your account is new. Business sellers have no wait beyond the hold above.` },
      { kind: "h", text: "Where the money goes" },
      { kind: "p", text: "Payouts go only to your Kopi Bank account, which you add when you go live or on the Balance page. It must be in your name, or your business's name: open a personal or a business account with Kopi Bank yourself, and we check with Kopi Bank that it's yours. Each payout shows on your Kopi Bank statement with its reference, and the Balance page lists every payout with the same reference." },
      { kind: "h", text: "A payout hasn't arrived" },
      { kind: "list", items: [
        "Check the Balance page (Balance and payouts in the simple menu). A payout marked On its way to the bank has left your SecurePay balance. It normally reaches Kopi Bank within minutes.",
        "Check our [status page](/status). If Kopi Bank or payouts are having problems, it says so there.",
        "Still missing after a few hours? [Contact us](/contact) with the payout reference.",
      ] },
    ],
    related: ["personal-sellers", "refunds", "disputes"],
  },
  {
    slug: "refunds",
    audience: "sellers",
    title: "Refund a payment",
    summary: "Give back all or part of a payment from your dashboard. The shopper gets an email and the money goes back the way they paid.",
    body: [
      { kind: "steps", items: [
        "Find the payment on Home (Overview with Developer tools on) or the Payments page. You can search by its reference (it starts with SP-), the order or the shopper's email.",
        "Choose Refund.",
        "Enter the amount. You can refund the whole payment or part of it, and refund again later, up to what the shopper paid.",
        "Confirm. The shopper gets a refund receipt by email with a reference that starts with RF-.",
      ] },
      { kind: "h", text: "Where the money comes from" },
      { kind: "p", text: `A refund comes out of your SecurePay balance. Our fee for the original payment isn't returned. If your balance is too low, the refund waits until it isn't.` },
      { kind: "h", text: "Where the money goes" },
      { kind: "p", text: "Back the way the shopper paid: to their card, or to their Kopi Bank account for Scan and Pay. Kopi Bank shows it on the shopper's statement as soon as it's done." },
      { kind: "h", text: "A payment you haven't taken yet" },
      { kind: "p", text: `If you collect card payments through your own website, a payment you haven't taken yet can be cancelled instead of refunded. The shopper's bank lets go of the money they set aside, and nothing is charged. A payment you don't take within ${F.holdDays} days is cancelled for you.` },
      { kind: "note", text: "Our [refund policy](/refund-policy) sets out what shoppers can expect from you, and what we do when a shopper asks us about a refund." },
    ],
    related: ["disputes", "getting-paid"],
  },
  {
    slug: "disputes",
    audience: "sellers",
    title: "When a shopper disputes a payment",
    summary: `A shopper can ask their bank to take a payment back. You have ${F.disputeDays} days to accept it or send your proof.`,
    body: [
      { kind: "p", text: "A dispute happens when a shopper tells their bank that something went wrong with a payment, for example that they didn't make it, or that what they bought never arrived. The bank gives the shopper the money back while it looks into it, and takes it from you." },
      { kind: "h", text: "What happens to your money" },
      { kind: "list", items: [
        "The disputed amount comes off your balance straight away.",
        `A dispute fee of ${F.disputeFee} also comes off. The fee stays even if you win, because the bank's work is the same either way.`,
        "If you win, the disputed amount comes back to your balance.",
      ] },
      { kind: "h", text: "What to do" },
      { kind: "p", text: `When a dispute opens, it appears on the Disputes page. You have ${F.disputeDays} days to answer. If you don't, we accept the dispute for you.` },
      { kind: "list", items: [
        "Accept: you agree the shopper should get the money back. The dispute closes.",
        "Challenge: you send your proof, and the shopper's bank decides.",
      ] },
      { kind: "p", text: "The Disputes page explains each reason in plain words and suggests the proof that helps most, such as a delivery record, your messages with the shopper or your refund policy." },
      { kind: "h", text: "Avoiding disputes" },
      { kind: "list", items: [
        "Use a name shoppers will recognise. It's what they see on their bank statement.",
        "Answer shoppers quickly. Most disputes start when a shopper can't reach the seller.",
        "If something went wrong, refund it yourself. A refund costs you no dispute fee.",
      ] },
    ],
    related: ["refunds", "getting-paid"],
  },
  {
    slug: "personal-sellers",
    audience: "sellers",
    title: "Selling without a registered business",
    summary: `Home bakers, crafters and tutors can sell as personal sellers: payment links, up to ${F.personalCap} a month.`,
    body: [
      { kind: "p", text: "You don't need a UEN to sell with SecurePay. Personal sellers take payments with payment links and QR codes, the same way businesses do." },
      { kind: "h", text: "Going live as a personal seller" },
      { kind: "steps", items: [
        "On the Go live page, choose that you're selling as yourself.",
        "Confirm who you are with Singpass. Your name from Singpass becomes your seller name, so shoppers see it at checkout and on their receipts. We keep only a masked version of your NRIC number.",
        "Give your Kopi Bank account. It must be in the same name as your Singpass record.",
      ] },
      { kind: "h", text: "The limits" },
      { kind: "list", items: [
        `You can take up to ${F.personalCap} in payments each calendar month. Shoppers can't pay you more until the next month starts.`,
        `The money from each payment waits ${F.personalWaitDays} days before it's paid out to you.`,
        "You sell with payment links and QR codes. API keys and webhooks, which need a developer, are for businesses.",
        "One person can have one personal seller account.",
      ] },
      { kind: "h", text: "Registered a business since?" },
      { kind: "p", text: "Move up to a business account from the Go live page by adding your UEN. You keep everything: your payments, links, balance and history. If you're already live, we check the change before it takes effect." },
    ],
    related: ["getting-started", "getting-paid"],
  },

  // --- Shoppers --------------------------------------------------------------------------
  {
    slug: "paying",
    audience: "shoppers",
    title: "Paying a shop that uses SecurePay",
    summary: "What you'll see when you pay, why you might be asked for a code, and where your receipt goes.",
    body: [
      { kind: "p", text: "When a shop uses SecurePay, you pay on a SecurePay page. The page shows the shop's name, what you're paying for and the amount, so you can check them before you pay." },
      { kind: "h", text: "Ways to pay" },
      { kind: "list", items: [
        "Card: enter your card details. The shop never sees your card number.",
        "PayNow: scan a QR code with Scan and Pay in your Kopi Bank app, and pay from your Kopi Bank account. See [Scan and Pay with Kopi Bank](/help/scan-and-pay).",
      ] },
      { kind: "h", text: "Being asked for a code" },
      { kind: "p", text: `We check every payment to protect you from fraud. Sometimes we, or your bank, ask you to confirm it's really you with a 6-digit code. Kopi Bank sends a message to the Messages section of its app: tap Approve payment there, or type the 6-digit code that came with it. A code lasts ${F.codeMinutes} minutes, and you can ask for a new one.` },
      { kind: "h", text: "Your receipt" },
      { kind: "p", text: "We email you a receipt with a PDF copy. It has a payment reference that starts with SP-. Keep it: it's the quickest way for the shop, or us, to find your payment." },
      { kind: "h", text: "If the page says we're checking your payment" },
      { kind: "p", text: "Sometimes the bank takes a moment to answer. Please don't pay again. Your payment will finish on its own, and you can follow it with your reference on the payment status page. You won't be charged twice." },
    ],
    related: ["check-a-payment", "scan-and-pay", "shopper-refunds"],
  },
  {
    slug: "scan-and-pay",
    audience: "shoppers",
    title: "Scan and Pay with Kopi Bank",
    summary: "Pay straight from your Kopi Bank account by scanning a QR code, with no card details to type.",
    body: [
      { kind: "steps", items: [
        "At checkout, choose PayNow, then Show PayNow QR.",
        "Open your Kopi Bank app, tap Pay, then Scan and Pay, and scan the QR code. Paying on the same phone? Tap Open Kopi Bank instead.",
        "Sign in to Kopi Bank if you need to. Check the shop's name, the amount and the reference, then tap Pay.",
        "Go back to the checkout. It shows that you've paid within a few seconds.",
      ] },
      { kind: "p", text: "The money leaves your Kopi Bank account straight away. Your statement shows it with the shop's name." },
      { kind: "h", text: "Changed your mind?" },
      { kind: "p", text: "Before you tap Pay, you can choose Pay by card instead on the checkout. If you've already paid, we use that payment, so you're never charged twice." },
      { kind: "h", text: "Refunds" },
      { kind: "p", text: "If the shop refunds you, the money goes back to the same Kopi Bank account. If a payment can't go ahead after you've paid, for example if the checkout ended, we send the money back to you automatically." },
    ],
    related: ["paying", "shopper-refunds"],
  },
  {
    slug: "check-a-payment",
    audience: "shoppers",
    title: "Check a payment or find a receipt",
    summary: "Look up any payment with its reference and your email address, even without an account.",
    body: [
      { kind: "steps", items: [
        "Open the payment status page. Your receipt email links straight to it.",
        "Enter the payment reference (it starts with SP-) and the email address you paid with.",
        "Enter the code we email you. You'll see the payment and its status for the next 15 minutes.",
      ] },
      { kind: "p", text: "With a SecurePay account, you can see all your payments in one place, and download your receipts, whenever you sign in." },
      { kind: "h", text: "What the status means" },
      { kind: "list", items: [
        "Paid: the payment went through.",
        "Being checked, do not pay again: we're waiting for the bank's answer. It will finish on its own.",
        "Declined, or not completed: no money was taken.",
        "Refunded or partly refunded: the shop has given money back to you.",
      ] },
    ],
    related: ["paying", "shopper-refunds"],
  },
  {
    slug: "shopper-refunds",
    audience: "shoppers",
    title: "Getting a refund",
    summary: "Refunds come from the shop. Here's how to ask, where the money goes, and what to do if the shop doesn't answer.",
    body: [
      { kind: "p", text: "SecurePay takes the payment for the shop, but the shop decides whether to refund it, under its own returns policy. So the first step is always to ask the shop." },
      { kind: "h", text: "When the shop refunds you" },
      { kind: "list", items: [
        "We email you a refund receipt with a reference that starts with RF-.",
        "The money goes back the way you paid: to your card, or to your Kopi Bank account for Scan and Pay.",
        "With Kopi Bank, it shows on your statement as soon as the shop sends it.",
      ] },
      { kind: "h", text: "If the shop doesn't help" },
      { kind: "p", text: `[Contact us](/contact) with your payment reference and we'll pass your request on to the shop. If you paid by card and still can't sort it out, you can dispute the payment with your bank within ${F.shopperDisputeDays} days of it leaving your account. In the Kopi Bank app, open the payment in Activity and choose Dispute.` },
      { kind: "p", text: "Our [refund policy](/refund-policy) has the full details." },
    ],
    related: ["check-a-payment", "paying"],
  },
];

export const HELP_BY_SLUG: Record<string, HelpArticle> = Object.fromEntries(HELP_ARTICLES.map((a) => [a.slug, a]));

export const AUDIENCE_LABEL: Record<HelpAudience, string> = { sellers: "For sellers", shoppers: "For shoppers" };
