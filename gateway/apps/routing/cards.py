"""Which of our test cards the Stripe sandbox can stand in for (docs/v2/ROUTING.md).

Card numbers never go to Stripe. Stripe asks integrations to test with its own test
PaymentMethods (pm_card_visa, ...) instead of card numbers, so each of our test cards that
has a Stripe twin with the same behaviour is sent as that twin. Everything else stays on the
SecurePay network:

* lost-reply and slow test cards (their behaviour only exists in our simulator);
* 3-D Secure cards (4000 0000 0000 3220, 4000 3220...): the proof comes from SecurePay Bank;
* cards issued by SecurePay Bank (4571 20...) and its debit cards (4571 30...);
* saved cards paying by network token and cryptogram (docs/v2/NETWORK-TOKENS.md);
* the red team's synthetic shopper banks (51BB BB00...), so a drill never floods Stripe.

These must match SIMULATOR-CONTRACT.md section 5 and simulator/apps/operations/test_cards.py.
"""
from datetime import date

VISA = "pm_card_visa"
MASTERCARD = "pm_card_mastercard"
DECLINED = "pm_card_visa_chargeDeclined"
NO_FUNDS = "pm_card_visa_chargeDeclinedInsufficientFunds"
EXPIRED = "pm_card_chargeDeclinedExpiredCard"
METHODS = (VISA, MASTERCARD, DECLINED, NO_FUNDS, EXPIRED)

_EXACT = {
    "4242424242424242": VISA,
    "5555555555554444": MASTERCARD,
    "4000000000009995": NO_FUNDS,
    "4000000000000002": DECLINED,
}
_RANGES = {  # the demo ranges (manage.py new_demo_card)
    "42424200": VISA,
    "55555500": MASTERCARD,
    "40000099": NO_FUNDS,
}
# What the gateway records when Stripe declines, in the simulator's words.
DECLINE_REASONS = {"insufficient_funds": "insufficient_funds", "expired_card": "expired_card"}


def _expired(month, year, today: date) -> bool:
    try:
        return (int(year), int(month)) < (today.year, today.month)
    except (TypeError, ValueError):
        return True


def stripe_method(card, today: date | None = None) -> str | None:
    """The Stripe test payment method for this card, or None if only our network can take it."""
    if getattr(card, "cryptogram", None):
        return None  # a network token: only SecurePay Bank can swap it for the card
    digits = "".join(c for c in str(getattr(card, "number", "") or "") if c.isdigit())
    if len(digits) != 16:
        return None
    method = _EXACT.get(digits) or _RANGES.get(digits[:8])
    if method is None:
        return None
    if _expired(card.expiry_month, card.expiry_year, today or date.today()):
        return EXPIRED
    return method
