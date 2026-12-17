"""PayNow QR codes in the SGQR format (EMVCo merchant-presented QR), for Kopi Bank.

Kopi Bank reads and makes the same QR codes Singapore's banks do, so a shopper scans the
checkout's QR with the bank app's Scan and Pay, and one account holder pays another from
their PayNow QR. A payload is a run of TLV fields (two-digit tag, two-digit length, value)
ending with a CRC16-CCITT checksum (tag 63):

    00 "01"                 payload format
    01 "11" or "12"         static (scan many times) or dynamic (one payment)
    26 PayNow account       00 "SG.PAYNOW", 01 proxy type (0 mobile, 2 UEN),
                            02 proxy, 03 amount editable (0 or 1), 04 expiry YYYYMMDD
    52 "0000"  53 "702"     merchant category, currency (SGD)
    54 amount               dollars, e.g. "12.50" (left out when the payer types it)
    58 "SG"  59 name  60 "Singapore"
    62 additional data      01 bill reference
    63 CRC

Nothing here moves money; paynow.py and transfers.py do.
"""
import re
from dataclasses import dataclass
from datetime import date

PAYNOW = "SG.PAYNOW"
MOBILE, UEN = "0", "2"
MOBILE_NUMBER = re.compile(r"^[89]\d{7}$")  # a Singapore mobile number, without +65
NAME_MAX = 25  # EMVCo merchant name
REFERENCE = re.compile(r"^[A-Za-z0-9-]{1,25}$")
MAX_PAYLOAD = 512


class NotPayNow(ValueError):
    """Not a PayNow QR code Kopi Bank can pay."""


@dataclass(frozen=True)
class PayNowCode:
    proxy_type: str  # MOBILE or UEN
    proxy: str  # 8 digits, or a UEN
    name: str
    amount: int | None  # SGD cents; None when the payer types it
    editable: bool
    reference: str
    expires: date | None


def _tlv(tag: str, value: str) -> str:
    if len(value) > 99:
        raise ValueError(f"field {tag} is too long")
    return f"{tag}{len(value):02d}{value}"


def crc16(data: str) -> str:
    crc = 0xFFFF
    for byte in data.encode():
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) if crc & 0x8000 else crc << 1
            crc &= 0xFFFF
    return f"{crc:04X}"


def _clean_name(name: str) -> str:
    text = " ".join("".join(c for c in name if c.isprintable() and ord(c) < 128).split())
    return (text or "PayNow")[:NAME_MAX]


def build(proxy_type: str, proxy: str, name: str, amount: int | None = None,
          reference: str = "", editable: bool | None = None,
          expires: date | None = None) -> str:
    """The payload for a QR. With an amount it is dynamic (one payment), else static."""
    editable = amount is None if editable is None else editable
    account = (_tlv("00", PAYNOW) + _tlv("01", proxy_type) + _tlv("02", proxy)
               + _tlv("03", "1" if editable else "0"))
    if expires is not None:
        account += _tlv("04", expires.strftime("%Y%m%d"))
    parts = [_tlv("00", "01"), _tlv("01", "12" if amount is not None else "11"),
             _tlv("26", account), _tlv("52", "0000"), _tlv("53", "702")]
    if amount is not None:
        parts.append(_tlv("54", f"{amount // 100}.{amount % 100:02d}"))
    parts += [_tlv("58", "SG"), _tlv("59", _clean_name(name)), _tlv("60", "Singapore")]
    if reference:
        parts.append(_tlv("62", _tlv("01", reference)))
    body = "".join(parts) + "6304"
    return body + crc16(body)


def _fields(text: str) -> dict[str, str]:
    out, i = {}, 0
    while i < len(text):
        if i + 4 > len(text) or not text[i:i + 4].isdigit():
            raise NotPayNow("broken field")
        tag, length = text[i:i + 2], int(text[i + 2:i + 4])
        value = text[i + 4:i + 4 + length]
        if len(value) != length:
            raise NotPayNow("broken field")
        out.setdefault(tag, value)
        i += 4 + length
    return out


def _amount(text: str) -> int:
    match = re.fullmatch(r"(\d{1,7})(?:\.(\d{1,2}))?", text)
    if not match:
        raise NotPayNow("bad amount")
    cents = int(match.group(1)) * 100 + int((match.group(2) or "0").ljust(2, "0"))
    if cents <= 0:
        raise NotPayNow("bad amount")
    return cents


def parse(payload: str) -> PayNowCode:
    """The PayNow details of a scanned payload. NotPayNow for anything else."""
    if not isinstance(payload, str) or not 20 <= len(payload) <= MAX_PAYLOAD:
        raise NotPayNow("not a QR payload")
    payload = payload.strip()
    if payload[-8:-4] != "6304" or crc16(payload[:-4]) != payload[-4:].upper():
        raise NotPayNow("checksum")
    top = _fields(payload[:-8])
    if top.get("00") != "01" or top.get("53", "702") != "702":
        raise NotPayNow("not SGD")
    account = None
    for tag in sorted(top):
        if "26" <= tag <= "51" and PAYNOW in top[tag]:
            sub = _fields(top[tag])
            if sub.get("00") == PAYNOW:
                account = sub
                break
    if account is None:
        raise NotPayNow("no PayNow account")
    proxy_type, proxy = account.get("01", ""), account.get("02", "").strip()
    if proxy_type == MOBILE:
        proxy = proxy.removeprefix("+65").removeprefix("65") if len(proxy) > 8 else proxy
        if not MOBILE_NUMBER.match(proxy):
            raise NotPayNow("bad mobile")
    elif proxy_type == UEN:
        proxy = proxy.upper()
        if not 9 <= len(proxy) <= 10:
            raise NotPayNow("bad UEN")
    else:
        raise NotPayNow("unknown proxy type")
    expires = None
    if account.get("04"):
        try:
            text = account["04"]
            expires = date(int(text[:4]), int(text[4:6]), int(text[6:8]))
        except (ValueError, IndexError):
            raise NotPayNow("bad expiry") from None
    amount = _amount(top["54"]) if top.get("54") else None
    editable = account.get("03", "1" if amount is None else "0") == "1" or amount is None
    extra = _fields(top["62"]) if top.get("62") else {}
    reference = extra.get("01", "")
    if reference and not REFERENCE.match(reference):
        reference = ""
    return PayNowCode(proxy_type=proxy_type, proxy=proxy, name=_clean_name(top.get("59", "")),
                      amount=amount, editable=editable, reference=reference, expires=expires)
