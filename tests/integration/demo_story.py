"""Real Volt & Co. orders for a lived-in demo: `bash deploy/demo.sh story`.

    python tests/integration/demo_story.py [--orders 100] [--per-hour 60] [--seed N]

`demo.sh traffic` fills the Fraud insights charts; this fills everything else. Each order is
made the way a shopper makes one: cart and delivery form on the shop, card on the hosted
checkout (signed in to a SecurePay customer account for most shoppers, so the account pages
have history), the emailed code when screening asks for one, back to the shop. Then the shop's
API key settles it like the back office would: capture, partial capture, refund, cancel or
leave it authorised. Nothing is written to any database directly (the demo-day rule: no
synthetic history in an audited gateway), so the screening, webhooks, receipts, shop orders
and dashboards all show what really happened.

Pace: every order comes from this machine's IP address, and the fraud model counts tries and
distinct cards per IP over one hour, so a fast run looks like card testing and gets blocked.
--per-hour 60 (one order a minute, with some jitter) stays well clear. For 1,000+ orders run
it in the background over two or three nights (`demo.sh story --orders 1000`), restocking the
shop between batches (demo.sh does that).

The same shoppers come back on every run: their emails are fixed (`<name>.volt@example.com`,
which go to Mailpit, never to Resend) and their password is in deploy/secrets/
demo_customer_password (made by demo.sh). A shopper who already has an account signs in.
"""
import argparse
import os
import random
import re
import ssl
import sys
import time
import uuid
from collections import Counter

import httpx

sys.path.insert(0, os.path.dirname(__file__))
from conftest import (  # noqa: E402
    BLOCKLISTED,
    GATEWAY_URL,
    MAILPIT_URL,
    MERCHANT_URL,
    Mailpit,
    _secret,
    session_id,
)

APPROVE_PREFIXES = ("42424200", "55555500")  # simulator demo ranges (SIMULATOR-CONTRACT.md 5)
DECLINE_PREFIX = "40000099"
MIN_GAP = float(os.environ.get("DEMO_STORY_MIN_GAP", "20"))  # s; local tests only

# Fictional shoppers. Fixed, so they come back on every run.
SHOPPERS = [
    ("Mei Lin Tan", "Blk 123 Clementi Ave 3, #05-67, Singapore 120123"),
    ("Arjun Nair", "18 Jalan Bukit Merah, #12-04, Singapore 150018"),
    ("Siti Nurhaliza Rahman", "Blk 456 Tampines St 42, #08-112, Singapore 520456"),
    ("Daniel Wong", "9 Holland Grove Rd, Singapore 278790"),
    ("Priya Menon", "Blk 211 Serangoon Ave 4, #03-21, Singapore 550211"),
    ("Jason Lim", "77 Robertson Quay, #10-03, Singapore 238254"),
    ("Nurul Aisyah", "Blk 302 Woodlands St 31, #06-40, Singapore 730302"),
    ("Kenji Sato", "1 Marina Blvd, #22-01, Singapore 018989"),
    ("Rachel Goh", "Blk 88 Toa Payoh Lor 4, #11-09, Singapore 310088"),
    ("Muhammad Faris", "Blk 640 Jurong West St 61, #04-77, Singapore 640640"),
    ("Chloe Ng", "25 Bishan St 21, #15-02, Singapore 573025"),
    ("Ravi Shankar", "Blk 15 Upper Boon Keng Rd, #09-33, Singapore 380015"),
    ("Amanda Teo", "3 Sentosa Gateway, #02-11, Singapore 098544"),
    ("Hafiz Ismail", "Blk 721 Yishun Ave 6, #07-58, Singapore 760721"),
    ("Grace Koh", "60 Paya Lebar Rd, #08-15, Singapore 409051"),
    ("Wei Jie Chua", "Blk 501 Ang Mo Kio Ave 5, #10-19, Singapore 560501"),
    ("Lakshmi Pillai", "12 Sunset Way, Singapore 597067"),
    ("Ethan Ho", "Blk 33 Punggol Field, #13-62, Singapore 828833"),
    ("Farah Hassan", "Blk 260 Bukit Batok East Ave 4, #05-23, Singapore 650260"),
    ("Marcus Yeo", "8 Orchard Turn, #18-04, Singapore 238872"),
    ("Hui Min Lee", "Blk 9 Marine Terrace, #06-88, Singapore 440009"),
    ("Vikram Singh", "35 Tanjong Pagar Rd, Singapore 088465"),
    ("Joanne Lau", "Blk 178 Bedok North Rd, #09-14, Singapore 460178"),
    ("Zul Azman", "Blk 410 Pasir Ris Dr 6, #12-301, Singapore 510410"),
]
GUEST_SHARE = 0.25  # a quarter of the shoppers never make an account

# Everyday baskets (SKUs from merchant migration 0005). MON-27 (S$549) is over the S$500 rule.
BASKETS = [
    ["CABLE-01"], ["MOUSE-01"], ["CHG-65"], ["STAND-PH"], ["HUB-01"], ["STAND-01"],
    ["SPK-01"], ["BUDS-01"], ["KEY-01"], ["HEAD-01"], ["MOUSE-01", "CABLE-01"],
    ["CHG-65", "CABLE-01"], ["KEY-01", "MOUSE-01"], ["HUB-01", "STAND-01"],
    ["BUDS-01", "CHG-65"], ["HEAD-01", "CABLE-01"], ["STAND-PH", "CABLE-01", "CHG-65"],
]
BIG_BASKET = ["MON-27"]

# What happens to an order (weights add up to 100).
PLAN = [
    ("captured", 52),            # paid and shipped
    ("captured_partial", 3),     # one item out of stock: capture less
    ("refund_partial", 9),       # captured, then part refunded
    ("refund_full", 4),          # captured, then fully refunded
    ("cancelled", 6),            # authorised, then cancelled by the shop
    ("authorised", 8),           # left for the back office (or the live demo) to capture
    ("declined", 5),             # bank says insufficient funds
    ("step_up", 6),              # over S$500, code entered, captured
    ("step_up_abandoned", 2),    # over S$500, code never entered
    ("blocked", 2),              # the block-list card
    ("abandoned", 3),            # left at the card page
]
ORDINARY = {"captured", "captured_partial", "refund_partial", "refund_full", "cancelled",
            "authorised"}
REFUND_REASONS = ["Item returned", "Damaged in delivery", "Customer changed mind",
                  "Wrong colour sent", "Late delivery goodwill"]


def luhn_ok(number: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(number)):
        d = int(ch)
        if i % 2:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
    return total % 10 == 0


def demo_card(rng: random.Random, prefix: str) -> str:
    body = prefix + "".join(str(rng.randrange(10)) for _ in range(15 - len(prefix)))
    return next(body + c for c in "0123456789" if luhn_ok(body + c))


def email_of(name: str) -> str:
    return ".".join(re.sub(r"[^a-z ]", "", name.lower()).split()) + ".volt@example.com"


def csrf(page: str) -> str:
    return re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', page).group(1)


class Shopper:
    """One fictional customer: a signed-in gateway browser (or a guest) and a card they reuse
    a few times before a 'new' one, as people do."""

    def __init__(self, name, address, guest, rng, make_client, password):
        self.name, self.address, self.email, self.guest = name, address, email_of(name), guest
        self.rng, self.make_client, self.password = rng, make_client, password
        self.gateway = make_client(GATEWAY_URL)
        self.signed_in = self.tried = self.stepped_up = False
        self.card, self.card_uses = "", 0

    def sign_in(self) -> None:
        if self.guest or self.signed_in or self.tried:
            return
        self.tried = True
        body = {"full_name": self.name, "email": self.email, "password": self.password,
                "remember": True, "privacy_consent": True}
        reply = self.gateway.post("/customer/register", json=body)
        if reply.status_code == 409:  # came back on a later run
            reply = self.gateway.post("/customer/sign-in", json={
                "email": self.email, "password": self.password, "remember": True})
        self.signed_in = reply.status_code in (200, 201)
        if not self.signed_in:
            print(f"      {self.email}: could not sign in ({reply.status_code}), pays as guest")

    def next_card(self) -> str:
        if not self.card or self.card_uses >= self.rng.randint(3, 6):
            self.card = demo_card(self.rng, self.rng.choice(APPROVE_PREFIXES))
            self.card_uses = 0
        self.card_uses += 1
        return self.card


def shop_order(shop: httpx.Client, shopper: Shopper, skus: list[str]) -> str | None:
    """Cart and delivery form on the shop. Returns the hosted checkout URL, or None if every
    item was sold out."""
    added = 0
    for sku in skus:
        page = shop.get("/").text
        reply = shop.post("/cart/add", data={"sku": sku, "csrfmiddlewaretoken": csrf(page)},
                          headers={"Referer": f"{MERCHANT_URL}/"})
        if reply.status_code == 302 and "/products/" not in reply.headers.get("location", ""):
            added += 1
    if not added:
        return None
    form = shop.get("/checkout").text
    started = shop.post("/checkout", headers={"Referer": f"{MERCHANT_URL}/checkout"}, data={
        "csrfmiddlewaretoken": csrf(form), "email": shopper.email,
        "full_name": shopper.name, "delivery_address": shopper.address})
    if started.status_code != 302:
        raise AssertionError(f"shop checkout answered {started.status_code}")
    return started.headers["location"]


def pay(shopper: Shopper, checkout_url: str, card: str, mailpit: Mailpit,
        enter_code: bool) -> dict:
    base = f"/checkout/{session_id({'checkout_url': checkout_url})}"
    browser = shopper.gateway
    browser.post(f"{base}/card", json={"number": card, "expiry_month": 12, "expiry_year": 2030,
                                       "cvc": "123", "privacy_consent": True}).raise_for_status()
    sent_after = time.time()
    result = browser.post(f"{base}/submit", json={}, timeout=40)
    result.raise_for_status()
    result = result.json()
    shopper.stepped_up = result.get("result") == "verification_required"
    if shopper.stepped_up and enter_code:
        email = mailpit.wait_for(shopper.email, "verification code", sent_after, timeout=60)
        code = re.search(r"verification code is (\d{6})", email["Text"]).group(1)
        time.sleep(shopper.rng.uniform(4, 15))  # reading the email
        done = browser.post(f"{base}/verify", json={"code": code}, timeout=40)
        done.raise_for_status()
        result = done.json()
    return result


def wait_status(api: httpx.Client, payment_id: str, wanted: set[str], timeout=45) -> dict:
    deadline = time.time() + timeout
    while True:
        payment = api.get(f"/v1/payments/{payment_id}").json()
        if payment["status"] in wanted or time.time() > deadline:
            return payment
        time.sleep(1.5)


def settle(api, rng, payment_id: str, outcome: str) -> str:
    key = lambda: {"Idempotency-Key": str(uuid.uuid4())}  # noqa: E731
    payment = wait_status(api, payment_id, {"authorised", "captured", "declined", "blocked",
                                            "cancelled", "failed"})
    if payment["status"] != "authorised":
        return payment["status"]
    if outcome == "cancelled":
        api.post(f"/v1/payments/{payment_id}/cancel", json={}, headers=key())
        return wait_status(api, payment_id, {"cancelled"})["status"]
    if outcome in ("authorised", "step_up_waiting"):
        return "authorised"
    body = {}
    if outcome == "captured_partial":
        body = {"amount": max(100, int(payment["amount"] * rng.uniform(0.5, 0.85)))}
    api.post(f"/v1/payments/{payment_id}/capture", json=body, headers=key())
    payment = wait_status(api, payment_id, {"captured"})
    if payment["status"] != "captured" or not outcome.startswith("refund"):
        return payment["status"]
    time.sleep(rng.uniform(3, 10))
    amount = payment["captured_amount"]
    if outcome == "refund_partial":
        amount = max(100, int(amount * rng.choice([0.2, 0.25, 0.3, 0.5])) // 10 * 10)
    reply = api.post(f"/v1/payments/{payment_id}/refunds", headers=key(),
                     json={"amount": amount, "reason": rng.choice(REFUND_REASONS)})
    return f"captured + refund {'part' if outcome == 'refund_partial' else 'full'}" \
        + ("" if reply.status_code in (200, 201, 202) else f" refused {reply.status_code}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--orders", type=int, default=40)
    parser.add_argument("--per-hour", type=float, default=60,
                        help="Average orders an hour (at most 180).")
    parser.add_argument("--seed", type=int, default=None)
    args = parser.parse_args()
    rng = random.Random(args.seed)  # nosec B311 - demo data, not security
    gap = max(MIN_GAP, 3600 / max(1.0, args.per_hour))
    password = _secret("demo_customer_password")
    ca = ssl.create_default_context(cafile=os.environ.get("CADDY_ROOT_CA"))
    clients: list[httpx.Client] = []

    def make_client(base_url, **kwargs) -> httpx.Client:
        client = httpx.Client(base_url=base_url, verify=ca, trust_env=False, timeout=30,
                              **kwargs)
        clients.append(client)
        return client

    api = make_client(GATEWAY_URL, headers={
        "Authorization": f"Bearer {_secret('securepay_api_key')}"})
    mailpit = Mailpit(make_client(MAILPIT_URL))
    guests = set(rng.sample(range(len(SHOPPERS)), round(len(SHOPPERS) * GUEST_SHARE)))
    shoppers = [Shopper(n, a, i in guests, rng, make_client, password)
                for i, (n, a) in enumerate(SHOPPERS)]
    outcomes, weights = zip(*PLAN)
    tally: Counter = Counter()
    base_gap, recent = gap, []
    print(f"Making {args.orders} real Volt & Co. orders through {MERCHANT_URL}, about "
          f"{3600 / gap:.0f} an hour (about {args.orders * gap / 3600:.1f} hours)")
    for n in range(1, args.orders + 1):
        shopper = rng.choice(shoppers)
        outcome = rng.choices(outcomes, weights)[0]
        big = outcome.startswith("step_up")
        card = {"declined": lambda: demo_card(rng, DECLINE_PREFIX),
                "blocked": lambda: BLOCKLISTED}.get(outcome, shopper.next_card)()
        status = "error"
        shopper.stepped_up = False
        try:
            shopper.sign_in()
            with make_client(MERCHANT_URL, follow_redirects=False) as shop:
                checkout_url = shop_order(shop, shopper, BIG_BASKET if big else rng.choice(BASKETS))
                if checkout_url is None:
                    status = "sold out"
                elif outcome == "abandoned":
                    shopper.gateway.get(f"/checkout/{session_id({'checkout_url': checkout_url})}")
                    status = "abandoned at card page"
                else:
                    result = pay(shopper, checkout_url, card, mailpit,
                                 enter_code=outcome != "step_up_abandoned")
                    if result.get("return_url"):
                        shop.get(result["return_url"])  # back to the shop, as the browser goes
                    match = re.search(r"payment_id=(pay_[0-9A-Za-z]{24})",
                                      result.get("return_url") or "")
                    if result.get("result") == "verification_required":
                        status = "waiting for code"
                    elif match:
                        status = settle(api, rng, match.group(1),
                                        "captured" if outcome == "step_up" else outcome)
                    else:
                        status = result.get("status") or result.get("result") or "?"
        except (httpx.HTTPError, AssertionError, AttributeError, KeyError) as exc:
            status = f"error ({type(exc).__name__}: {str(exc)[:80]})"
        tally[(outcome, status.split(" (")[0])] += 1
        print(f"  {n:4d} {time.strftime('%H:%M:%S')} {outcome:17s} -> {status}", flush=True)
        # An ordinary order that screening blocked or stepped up means the per-IP counts are
        # starting to look like card testing: slow down (up to 4 times slower).
        if outcome in ORDINARY:
            recent.append(status in ("blocked", "not_completed") or shopper.stepped_up)
            if len(recent) >= 10 and sum(recent[-10:]) >= 3 and gap < base_gap * 4:
                gap *= 2
                recent.clear()
                print(f"      screening is flagging ordinary orders: slowing to about "
                      f"{3600 / gap:.0f} an hour", flush=True)
        if n < args.orders:
            time.sleep(gap * rng.uniform(0.6, 1.4))
    for client in clients:
        client.close()
    print("\nPlanned            Result")
    for (outcome, status), count in sorted(tally.items()):
        print(f"  {outcome:17s} {status:30s} {count}")
    errors = sum(c for (_, s), c in tally.items() if s.startswith("error"))
    print(f"\n{errors} errors. Shoppers sign in at {GATEWAY_URL}/account with "
          "<name>.volt@example.com (e.g. mei.lin.tan.volt@example.com) and the password in "
          "deploy/secrets/demo_customer_password.")
    return 1 if errors > args.orders // 10 else 0


if __name__ == "__main__":
    sys.exit(main())
