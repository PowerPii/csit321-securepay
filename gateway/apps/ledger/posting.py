"""Post journal entries for captures and refunds.

Call these inside the transaction that changes the payment or refund, with the payment row
locked, next to the outbox event (CONTRIBUTING rule 3). If posting fails, the state change
and the event roll back with it, so the books and the payments can never disagree.
"""
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.common.ids import new_id
from apps.fx.currencies import SETTLEMENT
from apps.ledger import fees
from apps.ledger.models import JournalEntry, JournalLine, LedgerAccount

Kind = LedgerAccount.Kind


def account(kind: str, merchant=None, currency: str = "SGD", *,
            livemode: bool = False) -> LedgerAccount:
    """The account of this kind (for this merchant) in this mode, created the first time it
    is needed."""
    merchant_id = merchant.pk if kind in LedgerAccount.MERCHANT_KINDS else None
    key = {"kind": kind, "merchant_id": merchant_id, "currency": currency,
           "livemode": livemode}
    found = LedgerAccount.objects.filter(**key).first()
    if found:
        return found
    try:
        with transaction.atomic():
            return LedgerAccount.objects.create(**key)
    except IntegrityError:  # another transaction created it first
        return LedgerAccount.objects.get(**key)


def post(*, kind: str, source_id: str, merchant, lines, livemode: bool = False, payment=None,
         refund=None, payout=None, description: str = "", occurred_at=None,
         backfilled: bool = False) -> JournalEntry:
    """Write one entry and its lines. `lines` is [(account, signed amount, memo)].

    Returns the existing entry if this source was already posted, so a repeated call is safe.
    """
    if not transaction.get_connection().in_atomic_block:
        raise RuntimeError("ledger entries must be posted inside the state change's transaction")
    lines = [(acc, amount, memo) for acc, amount, memo in lines if amount != 0]
    if len(lines) < 2:
        raise ValueError("a journal entry needs at least two non-zero lines")
    totals: dict[str, int] = {}
    for acc, amount, _ in lines:
        totals[acc.currency] = totals.get(acc.currency, 0) + amount
    if any(totals.values()):
        raise ValueError(f"journal entry does not balance: {totals}")
    if any(acc.livemode != livemode for acc, _, _ in lines):
        raise ValueError("a journal entry cannot mix test and live accounts")

    existing = JournalEntry.objects.filter(kind=kind, source_id=source_id).first()
    if existing:
        return existing
    entry = JournalEntry(public_id=new_id("jrn"), kind=kind, source_id=source_id,
                         payment=payment, refund=refund, payout=payout, merchant=merchant,
                         livemode=livemode, description=description, occurred_at=occurred_at or timezone.now(),
                         backfilled=backfilled)
    entry.save(force_insert=True)
    JournalLine.objects.bulk_create(
        JournalLine(entry=entry, account=acc, amount=amount, currency=acc.currency, memo=memo)
        for acc, amount, memo in lines)
    return entry


def post_capture(payment, *, backfilled: bool = False) -> JournalEntry:
    """Gross in from the network; fees to us; reserve and net to the merchant. Always SGD.

    Dr network_clearing  gross
    Cr fee_revenue       fee
    Cr fee_revenue       fx_fee   (v2, payments in another currency only)
    Cr merchant_reserve  reserve
    Cr merchant_available net
    """
    s = fees.split(payment.captured_settlement_amount, fx_fee_bps=payment.fx_fee_bps)
    m, cur, live = payment.merchant, SETTLEMENT, payment.livemode
    lines = [
        (account(Kind.NETWORK_CLEARING, currency=cur, livemode=live), s.gross, "gross"),
        (account(Kind.FEE_REVENUE, currency=cur, livemode=live), -s.fee, "fee"),
    ]
    if s.fx_fee:
        lines.append((account(Kind.FEE_REVENUE, currency=cur, livemode=live), -s.fx_fee,
                      "fx_fee"))
    lines += [
        (account(Kind.MERCHANT_RESERVE, m, cur, livemode=live), -s.reserve, "reserve"),
        (account(Kind.MERCHANT_AVAILABLE, m, cur, livemode=live), -s.net, "net"),
    ]
    return post(
        kind=JournalEntry.Kind.CAPTURE, source_id=payment.public_id, payment=payment,
        merchant=m, livemode=live, description=f"Capture {payment.reference}",
        occurred_at=payment.captured_at, backfilled=backfilled, lines=lines)


def post_refund(refund, *, backfilled: bool = False) -> JournalEntry:
    """The merchant pays the refund back out through the network, in SGD. Fees stay ours.

    Dr merchant_available amount
    Cr network_clearing   amount
    """
    payment = refund.payment
    m, cur, live = payment.merchant, SETTLEMENT, payment.livemode
    amount = refund.settlement_amount
    return post(
        kind=JournalEntry.Kind.REFUND, source_id=refund.public_id, payment=payment,
        refund=refund, merchant=m, livemode=live, description=f"Refund {refund.reference}",
        occurred_at=refund.completed_at, backfilled=backfilled,
        lines=[
            (account(Kind.MERCHANT_AVAILABLE, m, cur, livemode=live), amount, "refund"),
            (account(Kind.NETWORK_CLEARING, currency=cur, livemode=live), -amount, "refund"),
        ])


def reserve_line(capture_entry: JournalEntry):
    return capture_entry.lines.filter(memo="reserve").select_related("account").first()


def post_reserve_release(capture_entry: JournalEntry) -> JournalEntry | None:
    """Move one capture's reserve to the merchant's available balance (after the hold).

    Dr merchant_reserve   reserve
    Cr merchant_available reserve

    Returns None when the capture held no reserve.
    """
    line = reserve_line(capture_entry)
    if line is None:
        return None
    amount = -line.amount  # the reserve line is a credit
    m, cur, live = capture_entry.merchant, line.currency, capture_entry.livemode
    return post(
        kind=JournalEntry.Kind.RESERVE_RELEASE, source_id=capture_entry.public_id,
        payment=capture_entry.payment, merchant=m, livemode=live,
        description=f"Reserve release for {capture_entry.description.removeprefix('Capture ')}",
        lines=[
            (account(Kind.MERCHANT_RESERVE, m, cur, livemode=live), amount, "release"),
            (account(Kind.MERCHANT_AVAILABLE, m, cur, livemode=live), -amount, "release"),
        ])


def post_payout(payout) -> JournalEntry:
    """Dr merchant_available amount, Cr network_clearing amount.

    The network's settlement funds pay the merchant directly in this slice; a separate bank
    account (and settlement files from the acquirer) come with the "settlement files" Could.
    """
    m, cur, live = payout.merchant, payout.currency, payout.livemode
    return post(
        kind=JournalEntry.Kind.PAYOUT, source_id=payout.public_id, payout=payout, merchant=m,
        livemode=live, description=f"Payout {payout.public_id}",
        occurred_at=payout.created_at,
        lines=[
            (account(Kind.MERCHANT_AVAILABLE, m, cur, livemode=live), payout.amount, "payout"),
            (account(Kind.NETWORK_CLEARING, currency=cur, livemode=live), -payout.amount,
             "payout"),
        ])


def post_dispute(dispute) -> JournalEntry:
    """v2 chargebacks: the cardholder's bank took the payment back through the network, and
    the merchant pays our dispute fee. The merchant's available balance can go below zero.

    Dr merchant_available amount + fee
    Cr network_clearing   amount
    Cr fee_revenue        fee
    """
    m, cur, live = dispute.merchant, dispute.currency, dispute.livemode
    available = account(Kind.MERCHANT_AVAILABLE, m, cur, livemode=live)
    lines = [(available, dispute.amount, "dispute"),
             (account(Kind.NETWORK_CLEARING, currency=cur, livemode=live), -dispute.amount,
              "dispute")]
    if dispute.fee:
        lines += [(available, dispute.fee, "dispute_fee"),
                  (account(Kind.FEE_REVENUE, currency=cur, livemode=live), -dispute.fee,
                   "dispute_fee")]
    return post(kind=JournalEntry.Kind.DISPUTE, source_id=dispute.public_id,
                payment=dispute.payment, merchant=m, livemode=live,
                description=f"Dispute {dispute.payment.reference}",
                occurred_at=dispute.created_at, lines=lines)


def post_dispute_won(dispute) -> JournalEntry:
    """v2 chargebacks: the merchant won, so the network pays the amount back. Fee kept.

    Dr network_clearing   amount
    Cr merchant_available amount
    """
    m, cur, live = dispute.merchant, dispute.currency, dispute.livemode
    return post(kind=JournalEntry.Kind.DISPUTE_WON, source_id=dispute.public_id,
                payment=dispute.payment, merchant=m, livemode=live,
                description=f"Dispute won {dispute.payment.reference}",
                occurred_at=dispute.closed_at, lines=[
                    (account(Kind.NETWORK_CLEARING, currency=cur, livemode=live),
                     dispute.amount, "dispute_won"),
                    (account(Kind.MERCHANT_AVAILABLE, m, cur, livemode=live),
                     -dispute.amount, "dispute_won")])


def merchant_balances(merchant, currency: str = "SGD", *, livemode: bool = False) -> dict:
    """{'available': cents, 'reserve': cents} for one merchant in one mode, from the ledger
    alone."""
    out = {}
    for kind, name in ((Kind.MERCHANT_AVAILABLE, "available"),
                       (Kind.MERCHANT_RESERVE, "reserve")):
        acc = LedgerAccount.objects.filter(kind=kind, merchant=merchant, currency=currency,
                                           livemode=livemode).first()
        out[name] = acc.balance() if acc else 0
    return out
