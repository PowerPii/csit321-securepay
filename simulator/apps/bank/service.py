"""Kopi Bank for the gateway (docs/v2/BANK.md): checking an account, and payouts.

Online banking is in personal.py, cards in cards.py, transfers and PayNow in transfers.py.

`verify` tells SecurePay whether an account number belongs to an account someone opened at
the bank, its type, and whether the name (and a business's UEN) SecurePay has on file
match it: the seller adds their own Kopi Bank account to SecurePay, which checks it here.
The bank never shows SecurePay the holder's name, balance or statement.

`transfer` credits that account for a gateway payout. The payout ID is the transfer's
identity: the same ID again returns the first credit, never a second one, and with a
different account or amount it is refused.
"""

import re
import secrets
import string

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.bank import transfers
from apps.bank.models import BankAccount, BankTransaction
from apps.common.http import ApiError, rfc3339
from apps.common.validation import is_integer

MERCHANT_ID = re.compile(r"^mer_[0-9A-Za-z]{24}$")
PAYOUT_ID = re.compile(r"^po_[0-9A-Za-z]{24}$")
FIELDS = {"transfer_id", "merchant_id", "merchant_name", "account_number", "amount",
          "currency", "livemode"}
VERIFY_FIELDS = {"account_number", "name", "registration_number"}
BANK = "Kopi Bank"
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
    if not isinstance(body["account_number"], str):
        raise ApiError(400, "invalid_field", "'account_number' must be a string.",
                       "account_number")
    body = {**body, "account_number": transfers.normalise_account_number(
        body["account_number"])}
    if not is_integer(body["amount"]) or not 1 <= body["amount"] <= 100_000_000:
        raise ApiError(400, "invalid_field", "'amount' must be 1 to 100000000 cents.", "amount")
    if body["currency"] != "SGD":
        raise ApiError(400, "currency_not_supported", "Only SGD is supported.", "currency")
    if type(body["livemode"]) is not bool:
        raise ApiError(400, "invalid_field", "'livemode' must be true or false.", "livemode")
    return body


def transfer(body: dict) -> tuple[BankTransaction, bool]:
    """(credit, created). Credits the seller's account once per transfer_id."""
    existing = (BankTransaction.objects.select_related("account")
                .filter(transfer_id=body["transfer_id"]).first())
    if existing is None:
        account = transfers.find_payee_account(body["account_number"])
        if account is None:
            raise ApiError(404, "account_not_found", "There is no Kopi Bank account with "
                           "this number.", "account_number")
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
                    livemode=body["livemode"], posted_at=timezone.now(),
                    description=f"SecurePay payout: {body['merchant_name']}"[:140])
            return credit, True
        except IntegrityError:
            existing = (BankTransaction.objects.select_related("account")
                        .get(transfer_id=body["transfer_id"]))
    if ((existing.account.account_number, existing.amount)
            != (body["account_number"], body["amount"])):
        raise ApiError(409, "transfer_id_conflict",
                       "This transfer_id was already used with a different request.",
                       "transfer_id")
    return existing, False


def parse_verify(body) -> dict:
    if not isinstance(body, dict):
        raise ApiError(400, "invalid_request", "Body must be a JSON object.")
    for name in body:
        if name not in VERIFY_FIELDS:
            raise ApiError(400, "invalid_field", f"Unknown field '{name}'.", name)
    for name in ("account_number", "name"):
        if not isinstance(body.get(name), str) or not body[name].strip():
            raise ApiError(400, "missing_field", f"'{name}' is required.", name)
    uen = body.get("registration_number")
    if uen is not None and not isinstance(uen, str):
        raise ApiError(400, "invalid_field", "'registration_number' must be a string.",
                       "registration_number")
    return {"account_number": transfers.normalise_account_number(body["account_number"]),
            "name": body["name"][:120],
            "registration_number": "".join((uen or "").split()).upper() or None}


def same_name(a: str, b: str) -> bool:
    """Names match ignoring case, spacing and punctuation (as the gateway's own check)."""
    def key(text: str) -> str:
        return " ".join("".join(c if c.isalnum() else " " for c in text.casefold()).split())
    return bool(key(a)) and key(a) == key(b)


def verify(body: dict) -> dict:
    """Whether SecurePay can pay out to this account. Yes/no answers only, never the name."""
    account = transfers.find_payee_account(body["account_number"])
    if account is None:
        return {"object": "account_verification", "bank": BANK, "found": False,
                "account_type": None, "name_matches": False,
                "registration_number_matches": None,
                "account_last4": body["account_number"].replace("-", "")[-4:]}
    uen = body["registration_number"]
    return {"object": "account_verification", "bank": BANK, "found": True,
            "account_type": account.kind, "name_matches": same_name(account.name, body["name"]),
            "registration_number_matches": (None if uen is None
                                            else uen == (account.registration_number or "")),
            "account_last4": account.account_number.replace("-", "")[-4:]}


def transaction_to_dict(t: BankTransaction) -> dict:
    return {"object": "bank_transaction", "reference": t.reference, "kind": t.kind,
            "transfer_id": t.transfer_id, "amount": t.amount, "currency": "SGD",
            "balance_after": t.balance_after, "livemode": t.livemode,
            "description": t.description, "created_at": rfc3339(t.created_at)}
