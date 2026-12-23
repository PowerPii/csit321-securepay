// v2 payment links (docs/v2/PAYMENT-LINKS.md): the page a shop's link or QR code opens,
// /pay/l/<token>. It shows the shop, the item and the price. Opening it creates nothing (a
// chat app's link preview must not make payments); "Continue to payment" makes this
// shopper's payment and opens the ordinary hosted checkout. The checkout sends the shopper
// back here with ?payment_id=..., and the page says thank you, so the shop needs no website.
import { useEffect, useState } from "react";
import { ApiError, getPaymentLink, startPaymentLink, type PaymentLinkPage } from "./api";
import { initials, money } from "./format";
import { Row, Shell, useFocusHeadingOnChange } from "./ui";
import { CheckIcon, CrossIcon } from "./checkout/icons";
import { loadFailure } from "./loadFailure";

type View = { kind: "loading" } | { kind: "missing" } | { kind: "failed" } | { kind: "link"; link: PaymentLinkPage };

export function paymentIdFromSearch(search: string): string | null {
  const id = new URLSearchParams(search).get("payment_id") ?? "";
  return /^pay_[0-9A-Za-z]{24}$/.test(id) ? id : null;
}

export default function LinkPage({ token, search = window.location.search }: { token: string; search?: string }) {
  const paymentId = paymentIdFromSearch(search);
  const [view, setView] = useState<View>({ kind: "loading" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const panel = useFocusHeadingOnChange(view.kind === "link" ? (view.link.payment ? "result" : "link") : view.kind);

  useEffect(() => {
    let live = true;
    getPaymentLink(token, paymentId)
      .then((link) => { if (live) setView({ kind: "link", link }); })
      .catch((err) => { if (live) setView({ kind: loadFailure(err) }); });
    return () => { live = false; };
  }, [token, paymentId, attempt]);

  async function pay() {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      const { session_id } = await startPaymentLink(token);
      window.location.assign(`/pay/${session_id}`);
    } catch (err) {
      setBusy(false);
      if (err instanceof ApiError && err.code === "payment_link_inactive") {
        setView((v) => (v.kind === "link" ? { kind: "link", link: { ...v.link, active: false } } : v));
      } else {
        setError(err instanceof ApiError ? err.message : "Something went wrong. Please try again.");
      }
    }
  }

  if (view.kind === "loading") {
    return <Shell status="Secure payment"><p className="muted center">Loading…</p></Shell>;
  }
  if (view.kind === "failed") {
    return (
      <Shell status="Secure payment">
        <section className="panel-right only" ref={panel}>
          <div className="result">
            <h1>We couldn't load this payment</h1>
            <p className="muted">Check your connection, then try again.</p>
            <button type="button" className="btn primary"
              onClick={() => { setView({ kind: "loading" }); setAttempt((n) => n + 1); }}>
              Try again
            </button>
          </div>
        </section>
      </Shell>
    );
  }
  if (view.kind === "missing") {
    return (
      <Shell status="Secure payment">
        <section className="panel-right only" ref={panel}>
          <div className="result">
            <h1>This payment link isn't valid</h1>
            <p className="muted">Check the link with the shop that sent it. No money was taken.</p>
          </div>
        </section>
      </Shell>
    );
  }

  const { link } = view;
  const price = money(link.amount, link.currency);
  let body;
  if (link.payment?.paid) {
    body = (
      <div className="result">
        <CheckIcon />
        <h1>Thank you for your payment</h1>
        <p className="muted">{price} paid to {link.merchant.name}</p>
        <dl className="box">
          <Row label="Item">{link.name}</Row>
          <Row label="Payment reference">{link.payment.reference}</Row>
          <Row label="Status"><span className="badge dark">Paid</span></Row>
        </dl>
        <p className="muted small">
          Keep the payment reference. {link.merchant.name} can find your payment with it, and you can check it
          any time on <a href="/guest/status">SecurePay's payment status page</a>.
        </p>
      </div>
    );
  } else if (link.payment) {
    body = (
      <div className="result">
        <CrossIcon />
        <h1>Your payment didn't go through</h1>
        <p className="muted">No money was taken. You can try again{link.active ? "" : " once the shop opens the link again"}.</p>
        {link.active && (
          <button className="btn primary" type="button" onClick={pay} disabled={busy}>Try again</button>
        )}
        {error && <p className="alert" role="alert">{error}</p>}
      </div>
    );
  } else {
    body = (
      <div className="form">
        <p className="store">
          <span className="store-mark" aria-hidden="true">{initials(link.merchant.name)}</span>
          <span className="store-name">{link.merchant.name}</span>
        </p>
        <h1>{link.name}</h1>
        {link.description && <p className="muted">{link.description}</p>}
        <p className="amount">{price}</p>
        {link.active ? (
          <>
            <button className="btn primary" type="button" onClick={pay} disabled={busy}>
              {busy ? "Opening checkout…" : "Continue to payment"}
            </button>
            <p className="muted small">You pay {link.merchant.name} by card on SecurePay's secure checkout.</p>
          </>
        ) : (
          <p className="box grey" role="status">{link.merchant.name} isn't taking payments on this link right now.</p>
        )}
        {error && <p className="alert" role="alert">{error}</p>}
      </div>
    );
  }

  return (
    <Shell status={link.payment?.paid ? "Payment complete" : "Secure payment"} livemode={link.livemode}>
      <section className="panel-right only" ref={panel}>{body}</section>
    </Shell>
  );
}
