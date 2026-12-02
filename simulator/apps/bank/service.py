"""SecurePay Bank: merchant business accounts and payout transfers (docs/v2/BANK.md).

Personal accounts (online banking) are in personal.py, their debit cards in cards.py.

`transfer` credits a merchant's account for a gateway payout. The merchant's account is
opened on its first transfer. The payout ID is the transfer's identity: the same ID again
returns the first credit, never a second one, and with a different amount it is refused.
"""
import re
import secrets
import string

from django.db import IntegrityError, transaction

from apps.bank.models import BankAccount, BankTransaction
from apps.common.http import ApiError, rfc3339
from apps.common.ids import new_id
from apps.common.validation import is_integer

MERCHANT_ID = re.compile(r"^mer_[0-9A-Za-z]{24}$")
PAYOUT_ID = re.compile(r"^po_[0-9A-Za-z]{24}$")
FIELDS = {"transfer_id", "merchant_id", "merchant_name", "amount", "currency", "livemode"}
BANK = "SecurePay Bank"
_REF = string.digits + string.ascii_uppercase


def _account_number() -> str:
    d = "".join(str(secrets.randbelow(10)) for _ in range(9))
    return f"{d[:3]}-{d[3:8]}-{d[8]}"


def masked(number: str) -> str:
    return "•••• " + number.replace("-", "")[-4:]


def parse_transfer(body) -> dict:
    if not isinstance(body, dict):
        raise ApiError(400, "invalid_request", "Body must be a JSON object.")
    for name in sorted(FIELDS):
        if name not in body:
            raise ApiError(400, "missing_field", f"'{name}' is required.", name)
    for name in body:
        if name not in FIELDS:
            raise ApiError(400, "invalid_field", f"Unknown field '{name}'.", name)
    if not PAYOUT_ID.match(str(body["transfer_id"])):
        raise ApiError(400, "invalid_field", "'transfer_id' must be a po_ ID.", "transfer_id")
    if not MERCHANT_ID.match(str(body["merchant_id"])):
        raise ApiError(400, "invalid_field", "'merchant_id' must be a mer_ ID.", "merchant_id")
    if not isinstance(body["merchant_name"], str) or not 1 <= len(body["merchant_name"]) <= 120:
        raise ApiError(400, "invalid_field", "'merchant_name' must be 1 to 120 characters.",
                       "merchant_name")
    if not is_integer(body["amount"]) or not 1 <= body["amount"] <= 100_000_000:
        raise ApiError(400, "invalid_field", "'amount' must be 1 to 100000000 cents.", "amount")
    if body["currency"] != "SGD":
        raise ApiError(400, "currency_not_supported", "Only SGD is supported.", "currency")
    if type(body["livemode"]) is not bool:
        raise ApiError(400, "invalid_field", "'livemode' must be true or false.", "livemode")
    return body


def _open(merchant_id: str, name: str) -> BankAccount:
    account = BankAccount.objects.filter(merchant_id=merchant_id).first()
    if account is not None:
        return account
    for _ in range(5):
        try:
            with transaction.atomic():
                return BankAccount.objects.create(
                    account_id=new_id("acct"), merchant_id=merchant_id, name=name,
                    account_number=_account_number())
        except IntegrityError:
            account = BankAccount.objects.filter(merchant_id=merchant_id).first()
            if account is not None:
                return account
    raise ApiError(503, "service_unavailable", "Could not open the account; try again.")


def transfer(body: dict) -> tuple[BankTransaction, bool]:
    """(credit, created). Credits the merchant's account once per transfer_id."""
    existing = (BankTransaction.objects.select_related("account")
                .filter(transfer_id=body["transfer_id"]).first())
    if existing is None:
        account = _open(body["merchant_id"], body["merchant_name"])
        try:
            with transaction.atomic():
                account = BankAccount.objects.select_for_update().get(pk=account.pk)
                account.balance += body["amount"]
                account.save(update_fields=["balance"])
                credit = BankTransaction.objects.create(
                    account=account, kind=BankTransaction.Kind.PAYOUT,
                    transfer_id=body["transfer_id"],
                    reference="SPB" + "".join(secrets.choice(_REF) for _ in range(9)),
                    amount=body["amount"], balance_after=account.balance,
                    livemode=body["livemode"],
                    description=f"SecurePay payout {body['transfer_id']}")
            return credit, True
        except IntegrityError:
            existing = (BankTransaction.objects.select_related("account")
                        .get(transfer_id=body["transfer_id"]))
    if (existing.account.merchant_id, existing.amount) != (body["merchant_id"], body["amount"]):
        raise ApiError(409, "transfer_id_conflict",
                       "This transfer_id was already used with a different request.",
                       "transfer_id")
    return existing, False


def transaction_to_dict(t: BankTransaction) -> dict:
    return {"object": "bank_transaction", "reference": t.reference, "kind": t.kind,
            "transfer_id": t.transfer_id, "amount": t.amount, "currency": "SGD",
            "balance_after": t.balance_after, "livemode": t.livemode,
            "description": t.description, "created_at": rfc3339(t.created_at)}


def account_to_dict(account: BankAccount | None, merchant_id: str) -> dict:
    if account is None:  # no payout yet: the account opens with the first one
        return {"object": "bank_account", "bank": BANK, "merchant_id": merchant_id,
                "opened": False, "account_id": None, "name": None, "account_number": None,
                "balance": 0, "currency": "SGD", "transactions": []}
    return {"object": "bank_account", "bank": BANK, "merchant_id": merchant_id,
            "opened": True, "account_id": account.account_id, "name": account.name,
            "account_number": masked(account.account_number), "balance": account.balance,
            "currency": "SGD", "created_at": rfc3339(account.created_at),
            "transactions": [transaction_to_dict(t) for t in account.transactions.all()[:50]]}


def account_for(merchant_id: str) -> dict:
    if not MERCHANT_ID.match(merchant_id):
        raise ApiError(400, "invalid_field", "Not a merchant ID.", "merchant_id")
    return account_to_dict(BankAccount.objects.filter(merchant_id=merchant_id).first(),
                           merchant_id)
