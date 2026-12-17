"""v2 monthly statements from Kopi Bank (docs/v2/STATEMENTS.md)."""
import re
import zlib
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from apps.bank import cards, statements
from apps.bank.models import BankAccount, BankTransaction
from apps.bank.test_personal import browser, post, sign_up  # noqa: F401  (fixture)

SGT = ZoneInfo("Asia/Singapore")
NOW = datetime(2026, 12, 18, 10, 0, tzinfo=SGT)


def _text(pdf_bytes: bytes) -> str:
    """The words drawn on every page of one of our PDFs."""
    out = []
    for raw in re.findall(rb"stream\r?\n(.*?)\r?\nendstream", pdf_bytes, re.DOTALL):
        try:
            raw = zlib.decompress(raw)
        except zlib.error:
            pass
        out += [m.decode("latin-1") for m in re.findall(rb"\((.*?)\) Tj", raw)]
    return "\n".join(out)


def _txn(account, amount, at, kind=BankTransaction.Kind.CARD_PAYMENT, status="posted",
         description="Volt & Co."):
    return BankTransaction.objects.create(
        account=account, kind=kind, status=status, reference=cards.new_reference(),
        amount=amount, description=description,
        posted_at=at if status == "posted" else None)


@pytest.fixture
def account(browser):  # noqa: F811
    sign_up(browser)
    acct = BankAccount.objects.get()
    BankAccount.objects.filter(pk=acct.pk).update(created_at=datetime(2026, 10, 20, tzinfo=SGT))
    acct.refresh_from_db()
    # Everything sign-up made moves to October, so November and December start clean.
    BankTransaction.objects.filter(account=acct).update(
        posted_at=datetime(2026, 10, 20, 12, tzinfo=SGT))
    return acct


def test_a_month_adds_up(account):
    opening = sum(account.transactions.values_list("amount", flat=True))
    _txn(account, -4_590, datetime(2026, 11, 3, 9, tzinfo=SGT))
    _txn(account, 20_000, datetime(2026, 11, 30, 23, 59, tzinfo=SGT),
         kind=BankTransaction.Kind.PAYOUT, description="SecurePay payout po_1")
    _txn(account, -1_000, datetime(2026, 12, 1, 0, 0, tzinfo=SGT))  # December in Singapore
    _txn(account, -2_500, datetime(2026, 11, 10, tzinfo=SGT), status="pending")
    _txn(account, -900, datetime(2026, 11, 11, tzinfo=SGT), status="cancelled")
    s = statements.build(account, 2026, 11, now=NOW)
    assert s["complete"] and s["opening"] == opening
    assert (s["money_in"], s["money_out"]) == (20_000, -4_590)
    assert s["closing"] == opening + 20_000 - 4_590
    assert [r["what"] for r in s["rows"]] == ["Card payment", "Transfer in"]
    assert s["rows"][-1]["balance"] == s["closing"]
    december = statements.build(account, 2026, 12, now=NOW)
    assert december["opening"] == s["closing"] and not december["complete"]
    assert december["pending"] == -2_500


def test_months_go_back_to_the_month_the_account_opened(account):
    months = [d["month"] for d in statements.listing(account, now=NOW)["data"]]
    assert months == ["2026-12", "2026-11", "2026-10"]
    first = statements.listing(account, now=NOW)["data"][0]
    assert first["complete"] is False and first["pdf_url"] == "/api/statements/2026-12.pdf"


def test_pdf_shows_the_account_and_no_test_wording(account):
    for i in range(40):
        _txn(account, -100 - i, datetime(2026, 11, 2 + i % 20, 9, i, tzinfo=SGT))
    body = statements.render(statements.build(account, 2026, 11, now=NOW))
    assert body.startswith(b"%PDF-")
    words = _text(body)
    assert "Account statement" in words and "Ana Tan" in words and account.account_number in words
    assert "Page 1 of 3" in words and "Page 3 of 3" in words
    for banned in ("test", "Test", "TEST", "sandbox", "Sandbox", "simulat"):
        assert banned not in words


def test_the_online_bank_lists_and_downloads_statements(browser, account):  # noqa: F811
    listing = browser.get("/bank/api/statements").json()
    assert listing["object"] == "list" and listing["count"] >= 3
    month = listing["data"][-1]["month"]
    r = browser.get(f"/bank/api/statements/{month}.pdf")
    assert r.status_code == 200 and r["Content-Type"] == "application/pdf"
    assert r["Cache-Control"] == "no-store"
    assert f"kopi-bank-statement-{account.account_number[-4:]}-{month}.pdf" in \
        r["Content-Disposition"]
    assert browser.get("/bank/api/statements/2019-01.pdf").status_code == 404
    assert browser.get("/bank/api/statements/latest.pdf").status_code == 400
    post(browser, "logout")
    assert browser.get("/bank/api/statements").status_code == 401
    assert browser.get(f"/bank/api/statements/{month}.pdf").status_code == 401
