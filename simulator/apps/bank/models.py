"""SecurePay Bank's accounts (v2 bank sandbox, docs/v2/BANK.md).

Slice 1: each merchant has a business account at SecurePay Bank. A gateway payout is a
transfer into it, credited once per payout ID, so the merchant can see the money arrive.
"""
from django.db import models


class BankAccount(models.Model):
    class Kind(models.TextChoices):
        BUSINESS = "business"

    account_id = models.CharField(max_length=32, unique=True)  # acct_...
    kind = models.CharField(max_length=16, choices=Kind.choices, default=Kind.BUSINESS)
    merchant_id = models.CharField(max_length=32, unique=True)
    name = models.CharField(max_length=120)
    account_number = models.CharField(max_length=14, unique=True)  # 123-45678-9 style
    balance = models.BigIntegerField(default=0)  # SGD cents
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.account_id} {self.name} {self.balance}"


class BankTransaction(models.Model):
    class Kind(models.TextChoices):
        PAYOUT = "payout"  # a credit from SecurePay (the acquirer) for a merchant payout

    account = models.ForeignKey(BankAccount, on_delete=models.PROTECT,
                                related_name="transactions")
    kind = models.CharField(max_length=16, choices=Kind.choices)
    transfer_id = models.CharField(max_length=32, unique=True)  # the gateway's po_ ID
    reference = models.CharField(max_length=16, unique=True)  # the bank's own reference
    amount = models.BigIntegerField()  # positive: money in
    balance_after = models.BigIntegerField()
    livemode = models.BooleanField(default=False)
    description = models.CharField(max_length=140)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
