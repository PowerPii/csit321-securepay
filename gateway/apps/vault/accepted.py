"""Which cards SecurePay takes (v2): cards Kopi Bank issued, checked before a card is vaulted.

SecurePay pays through one bank, Kopi Bank, so it takes the cards Kopi Bank issues: its
virtual cards (4571 20) and its debit cards (4571 30). Anything else is turned away at card
entry, before the number is encrypted into the vault or sent anywhere, so a real card typed
into the page is never stored.

Payments in test mode also take the documented test cards and demo ranges
(SIMULATOR-CONTRACT.md section 5), so integrations, the S4 failure drills and demos keep
working. The red team's synthetic shopper banks (51BB BB00 ...) share their shape with real
Mastercard numbers, so they are taken only on a red-team drill's own payments.

Must match simulator/apps/operations/test_cards.py and the walkthrough's blocklisted card.
"""
import re

from apps.common.carddata import luhn_ok

KOPI_BANK_BINS = ("457120", "457130")  # virtual cards, debit cards
TEST_CARDS = frozenset({
    "4242424242424242", "5555555555554444", "4000000000009995", "4000000000000002",
    "4000000000000119", "4000000000000127", "4000000000000135", "4000000000003220",
    "4000000000000101"})  # 0101: on the screening blocklist (docs/DEMO-WALKTHROUGH.md)
TEST_RANGES = ("42424200", "55555500", "40000099", "40000119", "40003220")
MESSAGE = "This card can't be used here. Pay with a Kopi Bank card, or with PayNow."


def digits_of(number) -> str:
    return re.sub(r"[ \-]", "", number) if isinstance(number, str) else ""


def kopi_bank_card(digits: str) -> bool:
    return digits[:6] in KOPI_BANK_BINS


def shopper_bank_card(digits: str) -> bool:
    return len(digits) == 16 and digits[:2] == "51" and digits[6:8] == "00"


def accepted(number, *, livemode: bool, red_team_drill: bool = False) -> bool:
    digits = digits_of(number)
    if kopi_bank_card(digits):
        return True
    if livemode:
        return False
    if digits in TEST_CARDS:
        return True
    if len(digits) == 16 and luhn_ok(digits) and digits[:8] in TEST_RANGES:
        return True
    return red_team_drill and shopper_bank_card(digits) and luhn_ok(digits)


def well_formed(number) -> bool:
    """A number the vault would accept: only then is "not taken here" the right answer."""
    digits = digits_of(number)
    return digits.isdigit() and 13 <= len(digits) <= 19 and luhn_ok(digits)
