"""ISO 8583-style messages of the SecurePay Network (v2, contracts/NETWORK-CONTRACT.md).

Real card networks send binary ISO 8583. We keep its vocabulary (message type indicators,
numbered data elements, two-digit response codes) and carry it as JSON, so a trace can be
read without a decoder:

    {"mti": "0100", "fields": {"2": "4242...", "3": "000000", "4": "000000004590", ...}}

Data elements used (all strings, as in ISO 8583):
  2 PAN, 3 processing code, 4 amount (12 digits, minor units), 7 transmission time
  (MMDDhhmmss UTC), 11 STAN (6 digits), 14 expiry (YYMM), 32 acquirer ID, 37 retrieval
  reference number (12), 38 authorisation code (6, approvals only), 39 response code,
  41 terminal ID, 42 card acceptor (merchant) ID, 48 additional data (v2 3-D Secure: "3DS2"
  + ECI + three_ds_id + CAVV, the bank's proof that the cardholder passed its challenge),
  49 currency (numeric, 702 = SGD),
  43 card acceptor name (v2 bank sandbox: the shop's name for the cardholder's statement),
  90 original data (follow-ups only: original MTI + STAN + RRN of the authorisation),
  25 message reason code (v2 chargebacks: the card scheme's dispute reason, 4 digits),
  72 data record (v2 chargebacks: the merchant's evidence, as plain text).

v2 network tokens (NETWORK-CONTRACT.md section 13): DE 48 on a 0100 can instead carry
"TKC1" + the token's one-time cryptogram, when DE 2 is a network token. Token management
travels as 0300/0310 (file update), from the acquirer to the bank's token service, with
the request in DE 48:
  "TR" + device ID (64 hex)                 make a token for the card in DE 2 / DE 14;
  "TC" + device ID + token reference (28)   a cryptogram for the amount in DE 4 and the
                                            shop in DE 42;
  "TD" + device ID + token reference        delete the token.
The 0310 answers in DE 48: "TR" + reference + token's last four + token expiry (YYMM);
"TC" + token number (16) + expiry (YYMM) + cryptogram (28); "TD" + reference.

Message types: 0100/0110 authorisation, 0220/0230 capture (completion advice), 0400/0410
cancel (reversal of the authorisation), 0200/0210 refund (financial request, DE3 200000).
Follow-ups carry no card number: they point at the authorisation through DE 90.

v2 chargebacks (NETWORK-CONTRACT.md section 12) also travel the other way, from the issuer
to the acquirer. As in ISO 8583, the last digit of the MTI says who started the message
(0 acquirer, 2 issuer), and the switch routes on it:
  0422/0432 chargeback (issuer reversal advice), DE 48 "CB" + the bank's case ID;
  0620/0630 the merchant's answer (acquirer administrative advice), DE 48 "AC" (accepts) or
            "RP" (representment, with the evidence in DE 72) + case ID;
  0622/0632 the outcome (issuer administrative advice), DE 48 "WN" (merchant won) or "LS"
            (merchant lost) + case ID.

v2 self-healing (NETWORK-CONTRACT.md section 14, docs/v2/SELF-HEALING.md):
  0120/0130 stand-in advice: the switch approved an authorisation for the issuer while the
            issuer could not be reached; the advice is the original 0100's fields with the
            switch's DE 38 and DE 39, delivered once the issuer is back;
  0800/0810 network management, DE 70 "301" (echo test): is the next node there? The
            switch's 0810 adds DE 48 "SF" + messages it holds for the issuer (6 digits) +
            the age of the oldest in seconds (6 digits).

The security code (CVC) never leaves the acquirer, and no service stores the PAN in clear.
"""
import secrets
import string
from datetime import UTC, datetime

AUTH_REQUEST = "0100"
AUTH_RESPONSE = "0110"
FINANCIAL_REQUEST = "0200"  # refund
ADVICE = "0220"  # capture: completion of an earlier authorisation
REVERSAL = "0400"  # cancel: reverses the authorisation and releases the hold
FOLLOW_UPS = (ADVICE, REVERSAL, FINANCIAL_REQUEST)
CHARGEBACK = "0422"  # v2: issuer -> acquirer, takes a captured payment back
DISPUTE_ANSWER = "0620"  # v2: acquirer -> issuer, the merchant accepts or challenges
DISPUTE_OUTCOME = "0622"  # v2: issuer -> acquirer, who won after a challenge
# v2 network tokens: acquirer -> token service (make, use, delete); DE 48 tag of a 0100.
TOKEN_REQUEST = "0300"  # nosec B105 (a message type)
TOKEN_RESPONSE = "0310"  # nosec B105 (a message type)
TOKEN_CRYPTOGRAM_TAG = "TKC1"  # nosec B105 (a DE 48 tag, not a secret)
# v2 self-healing: the switch's stand-in advice and the echo test.
STAND_IN_ADVICE = "0120"
NETWORK_MANAGEMENT = "0800"
ECHO_TEST = "301"  # DE 70
DISPUTE_MESSAGES = (CHARGEBACK, DISPUTE_ANSWER, DISPUTE_OUTCOME)
FROM_ISSUER = (CHARGEBACK, DISPUTE_OUTCOME)  # the switch sends these to the acquirer
RESPONSE_MTI = {AUTH_REQUEST: AUTH_RESPONSE, FINANCIAL_REQUEST: "0210", ADVICE: "0230",
                REVERSAL: "0410", CHARGEBACK: "0432", DISPUTE_ANSWER: "0630",
                DISPUTE_OUTCOME: "0632", TOKEN_REQUEST: TOKEN_RESPONSE,
                STAND_IN_ADVICE: "0130", NETWORK_MANAGEMENT: "0810"}
# DE 25 for a chargeback: the reason the cardholder gave, as Visa-style codes 10.4, 13.1, 13.3.
REASON_CODES = {"fraudulent": "1040", "product_not_received": "1301",
                "product_unacceptable": "1303"}
PURCHASE = "000000"  # DE3: goods and services, default accounts
REFUND = "200000"  # DE3: refund (returns)
SGD = "702"
ACQUIRER_ID = "SPACQ01"  # DE32: the SecurePay acquirer
TERMINAL_ID = "SPGW0001"  # DE41: the gateway

APPROVED = "00"
DO_NOT_HONOUR = "05"
INSUFFICIENT_FUNDS = "51"
EXPIRED_CARD = "54"
INVALID_CARD_NUMBER = "14"  # v2 issuing: no such card in the bank's range
EXCEEDS_LIMIT = "61"  # v2 issuing: over the issued card's spending limit
RESTRICTED_CARD = "62"  # v2 issuing: cancelled, or a single-use card already used
NO_SUCH_ISSUER = "15"
NO_RECORD = "25"  # v2 chargebacks: unable to locate the original transaction
ISSUER_UNAVAILABLE = "91"
SYSTEM_MALFUNCTION = "96"

RESPONSE_TEXT = {
    APPROVED: "Approved",
    DO_NOT_HONOUR: "Do not honour",
    INSUFFICIENT_FUNDS: "Insufficient funds",
    EXPIRED_CARD: "Expired card",
    INVALID_CARD_NUMBER: "Invalid card number",
    EXCEEDS_LIMIT: "Exceeds amount limit",
    RESTRICTED_CARD: "Restricted card",
    NO_SUCH_ISSUER: "No such issuer",
    NO_RECORD: "Unable to locate record",
    ISSUER_UNAVAILABLE: "Issuer unavailable",
    SYSTEM_MALFUNCTION: "System malfunction",
}

# What the simulator's operation record says for each decline (simulator-operation schema).
DECLINE_REASON = {
    DO_NOT_HONOUR: "card_declined",
    INSUFFICIENT_FUNDS: "insufficient_funds",
    EXPIRED_CARD: "expired_card",
    INVALID_CARD_NUMBER: "card_declined",
    EXCEEDS_LIMIT: "insufficient_funds",
    RESTRICTED_CARD: "card_declined",
    NO_SUCH_ISSUER: "card_declined",
    ISSUER_UNAVAILABLE: "issuer_unavailable",
    SYSTEM_MALFUNCTION: "issuer_unavailable",
}

_DIGITS = string.digits
_ALNUM = string.digits + string.ascii_uppercase


def _random(alphabet: str, n: int) -> str:
    return "".join(secrets.choice(alphabet) for _ in range(n))


def masked(pan: str) -> str:
    """First six and last four, as a trace may show them."""
    return f"{pan[:6]}{'*' * max(len(pan) - 10, 0)}{pan[-4:]}" if len(pan) > 10 else "****"


def authorisation_request(*, pan: str, expiry_month: int, expiry_year: int, amount: int,
                          merchant_id: str, now: datetime | None = None,
                          authentication: dict | None = None,
                          merchant_name: str | None = None,
                          cryptogram: str | None = None) -> dict:
    now = (now or datetime.now(UTC)).astimezone(UTC)
    message = {
        "mti": AUTH_REQUEST,
        "fields": {
            "2": pan,
            "3": PURCHASE,
            "4": f"{amount:012d}",
            "7": now.strftime("%m%d%H%M%S"),
            "11": _random(_DIGITS, 6),
            "14": f"{expiry_year % 100:02d}{expiry_month:02d}",
            "32": ACQUIRER_ID,
            "37": _random(_ALNUM, 12),
            "41": TERMINAL_ID,
            "42": merchant_id[-15:],
            "49": SGD,
        },
    }
    if merchant_name:
        message["fields"]["43"] = merchant_name.strip()[:40]
    if authentication:
        message["fields"]["48"] = (f"3DS2{authentication['eci']}"
                                   f"{authentication['three_ds_id']}{authentication['cavv']}")
    if cryptogram:  # v2 network tokens: DE 2 is a token, and this is its one-time proof
        message["fields"]["48"] = TOKEN_CRYPTOGRAM_TAG + cryptogram
    return message


def token_request(*, request: str, pan: str | None = None, expiry_month: int | None = None,
                  expiry_year: int | None = None, amount: int | None = None,
                  merchant_id: str | None = None, now: datetime | None = None) -> dict:
    """A 0300 to the bank's token service. `request` is DE 48 ("TR", "TC" or "TD" + ...)."""
    now = (now or datetime.now(UTC)).astimezone(UTC)
    fields = {"7": now.strftime("%m%d%H%M%S"), "11": _random(_DIGITS, 6), "32": ACQUIRER_ID,
              "37": _random(_ALNUM, 12), "48": request}
    if pan is not None:
        fields["2"] = pan
        fields["14"] = f"{expiry_year % 100:02d}{expiry_month:02d}"
    if amount is not None:
        fields["4"] = f"{amount:012d}"
        fields["49"] = SGD
    if merchant_id is not None:
        fields["42"] = merchant_id[-15:]
    return {"mti": TOKEN_REQUEST, "fields": fields}


def echo_test(now: datetime | None = None) -> dict:
    """A 0800 echo test (v2 self-healing): answered by the next node, if it is there."""
    now = (now or datetime.now(UTC)).astimezone(UTC)
    return {"mti": NETWORK_MANAGEMENT, "fields": {
        "7": now.strftime("%m%d%H%M%S"), "11": _random(_DIGITS, 6), "32": ACQUIRER_ID,
        "70": ECHO_TEST}}


def stand_in_advice(request: dict, auth_code: str) -> dict:
    """The 0120 the switch keeps for the issuer after approving `request` in its place."""
    fields = dict(request.get("fields", {}))
    fields["38"], fields["39"] = auth_code, APPROVED
    return {"mti": STAND_IN_ADVICE, "fields": fields}


def original_data(network: dict) -> str:
    """DE 90 for a follow-up: the authorisation's MTI, STAN and RRN (22 characters)."""
    return f"{AUTH_REQUEST}{network['stan']}{network['rrn']}"


def valid_original_data(value) -> bool:
    return (isinstance(value, str) and len(value) == 22 and value.startswith(AUTH_REQUEST)
            and value[4:10].isdigit() and all(c in _ALNUM for c in value[10:]))


def follow_up(*, mti: str, amount: int, merchant_id: str, original: dict,
              now: datetime | None = None) -> dict:
    """A capture (0220), cancel (0400) or refund (0200) for an earlier authorisation."""
    now = (now or datetime.now(UTC)).astimezone(UTC)
    return {
        "mti": mti,
        "fields": {
            "3": REFUND if mti == FINANCIAL_REQUEST else PURCHASE,
            "4": f"{amount:012d}",
            "7": now.strftime("%m%d%H%M%S"),
            "11": _random(_DIGITS, 6),
            "32": ACQUIRER_ID,
            "37": _random(_ALNUM, 12),
            "41": TERMINAL_ID,
            "42": merchant_id[-15:],
            "49": SGD,
            "90": original_data(original),
        },
    }


def dispute_message(*, mti: str, original: str, case: str, amount: int | None = None,
                    reason_code: str | None = None, text: str | None = None,
                    now: datetime | None = None) -> dict:
    """A chargeback (0422), merchant answer (0620) or outcome (0622) for a captured payment.

    `original` is the authorisation's DE 90; `case` is DE 48 (two letters + the case ID).
    """
    now = (now or datetime.now(UTC)).astimezone(UTC)
    fields = {"7": now.strftime("%m%d%H%M%S"), "11": _random(_DIGITS, 6),
              "37": _random(_ALNUM, 12), "48": case, "49": SGD, "90": original}
    if amount is not None:
        fields["4"] = f"{amount:012d}"
    if reason_code:
        fields["25"] = reason_code
    if text:
        fields["72"] = text
    return {"mti": mti, "fields": fields}


def response_to(request: dict, code: str, auth_code: str | None = None) -> dict:
    """The response for a request: echoes the keys the acquirer matches on, never the PAN.

    Only an approved authorisation gets an authorisation code (DE 38).
    """
    fields = request.get("fields", {})
    out = {k: fields[k] for k in ("3", "4", "7", "11", "32", "37", "41", "42", "49", "70",
                                  "90")
           if k in fields}
    if request.get("mti") in DISPUTE_MESSAGES and "48" in fields:
        out["48"] = fields["48"]  # the case, so the sender can match the answer
    out["39"] = code
    mti = request.get("mti")
    if code == APPROVED and mti == AUTH_REQUEST:
        out["38"] = auth_code or _random(_ALNUM, 6)
    return {"mti": RESPONSE_MTI.get(mti, AUTH_RESPONSE), "fields": out}


def response_code(message: dict | None) -> str:
    try:
        code = message["fields"]["39"]
    except (KeyError, TypeError):
        return SYSTEM_MALFUNCTION
    return code if isinstance(code, str) and len(code) == 2 else SYSTEM_MALFUNCTION
