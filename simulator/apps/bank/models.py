"""SecurePay Bank's accounts (v2 bank sandbox, docs/v2/BANK.md).

- Business accounts (slice 1): one per merchant. A gateway payout is a transfer into it,
  credited once per payout ID.
- Personal accounts (slice 2): a shopper opens one on the bank's own site. It comes with
  sandbox money and a Visa debit card in the bank's range `4571 30`. The issuer node decides
  each payment on that card against the account: a hold while authorised (`pending`), a
  posting when captured, a credit for a refund.

The card number and security code are never stored: the bank derives them from the account
with its key, as it does the 3-D Secure codes, and keeps a keyed hash to find the account.
"""
from django.db import models


class BankAccount(models.Model):
    class Kind(models.TextChoices):
        BUSINESS = "business"
        PERSONAL = "personal"

    account_id = models.CharField(max_length=32, unique=True)  # acct_...
    kind = models.CharField(max_length=16, choices=Kind.choices, default=Kind.BUSINESS)
    merchant_id = models.CharField(max_length=32, unique=True, null=True, blank=True)
    name = models.CharField(max_length=120)
    account_number = models.CharField(max_length=14, unique=True)  # 123-45678-9 style
    balance = models.BigIntegerField(default=0)  # SGD cents, posted transactions only
    created_at = models.DateTimeField(auto_now_add=True)
    # personal accounts (slice 2)
    email = models.EmailField(unique=True, null=True, blank=True)
    password_hash = models.CharField(max_length=200, blank=True)
    card_pan_hash = models.CharField(max_length=64, unique=True, null=True, blank=True)
    card_last4 = models.CharField(max_length=4, blank=True)
    card_expiry_month = models.PositiveSmallIntegerField(null=True, blank=True)
    card_expiry_year = models.PositiveSmallIntegerField(null=True, blank=True)
    failed_logins = models.PositiveSmallIntegerField(default=0)
    locked_until = models.DateTimeField(null=True, blank=True)
    opened_from = models.CharField(max_length=64, blank=True)  # keyed hash of the IP
    # v2 privacy tech (docs/v2/ZK-AGE.md): the shopper's date of birth, as the bank knows it.
    # It never leaves the bank: shops only get a zero-knowledge proof of "old enough".
    birth_date = models.DateField(null=True, blank=True)

    def __str__(self):
        return f"{self.account_id} {self.kind} {self.name} {self.balance}"


class BankTransaction(models.Model):
    class Kind(models.TextChoices):
        PAYOUT = "payout"  # a credit from SecurePay (the acquirer) for a merchant payout
        DEPOSIT = "deposit"  # the sandbox money a personal account opens with
        CARD_PAYMENT = "card_payment"  # a debit card payment: pending hold, then posted
        CARD_REFUND = "card_refund"  # a merchant refund back to the card
        # v2 chargebacks (docs/v2/CHARGEBACKS.md)
        DISPUTE_CREDIT = "dispute_credit"  # the money back while the bank disputes a payment
        DISPUTE_REVERSAL = "dispute_reversal"  # taken again: the shop won the dispute

    class Status(models.TextChoices):
        PENDING = "pending"  # authorised, money held, not yet taken
        POSTED = "posted"
        CANCELLED = "cancelled"  # an authorisation the merchant cancelled: hold released

    account = models.ForeignKey(BankAccount, on_delete=models.PROTECT,
                                related_name="transactions")
    kind = models.CharField(max_length=16, choices=Kind.choices)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.POSTED)
    transfer_id = models.CharField(max_length=32, unique=True, null=True, blank=True)  # po_
    reference = models.CharField(max_length=16, unique=True)  # the bank's own reference
    amount = models.BigIntegerField()  # positive: money in; negative: money out
    balance_after = models.BigIntegerField(null=True, blank=True)  # once posted
    livemode = models.BooleanField(default=False)
    description = models.CharField(max_length=140)
    stan = models.CharField(max_length=6, blank=True)  # card payments: the 0100's keys
    rrn = models.CharField(max_length=12, blank=True)
    authorised_amount = models.BigIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    posted_at = models.DateTimeField(null=True, blank=True)
    # v2 chargebacks: a card payment approved with the bank's 3-D Secure proof (DE 48), and
    # for a refund or dispute line, the card payment it belongs to.
    three_ds = models.BooleanField(default=False)
    original = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True,
                                 related_name="followers")

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["stan", "rrn"], name="bank_txn_keys")]


class BankDispute(models.Model):
    """A card payment the account holder disputes (v2 chargebacks, docs/v2/CHARGEBACKS.md).

    The bank credits the money back at once and charges it back to the shop over the
    network. The shop accepts (closed, the holder keeps the money) or answers with
    evidence; the holder then reads the answer and decides who is right.
    """

    class Reason(models.TextChoices):
        FRAUDULENT = "fraudulent"  # "I didn't make this payment"
        PRODUCT_NOT_RECEIVED = "product_not_received"
        PRODUCT_UNACCEPTABLE = "product_unacceptable"  # not as described, or faulty

    class Status(models.TextChoices):
        OPEN = "open"  # charged back, waiting for the shop
        SHOP_ANSWERED = "shop_answered"  # the shop challenged; the holder decides
        RESOLVED_FOR_YOU = "resolved_for_you"  # the holder keeps the money
        RESOLVED_FOR_SHOP = "resolved_for_shop"  # the money went back to the shop

    case_id = models.CharField(max_length=10, unique=True)  # DE 48 carries it after 2 letters
    account = models.ForeignKey(BankAccount, on_delete=models.PROTECT, related_name="disputes")
    payment = models.OneToOneField(BankTransaction, on_delete=models.PROTECT,
                                   related_name="dispute")
    reason = models.CharField(max_length=24, choices=Reason.choices)
    details = models.CharField(max_length=500, blank=True)  # the holder's own words
    amount = models.BigIntegerField()  # SGD cents
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.OPEN)
    shop_answer = models.TextField(blank=True)  # the merchant's evidence (DE 72)
    created_at = models.DateTimeField(auto_now_add=True)
    closed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]


class BankSession(models.Model):
    """A signed-in browser on the bank's site: only a hash of the cookie's token is kept."""

    token_hash = models.CharField(max_length=64, unique=True)
    account = models.ForeignKey(BankAccount, on_delete=models.CASCADE, related_name="sessions")
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
