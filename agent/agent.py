"""A SecurePay shopping agent: buys at the demo shop under a shopper's mandate (v2).

    pip install httpx cryptography
    python agent/agent.py keygen                         # once: makes agent/agent-key.pem
    #   ... the shopper pastes the printed public key on their account page (AI agents),
    #   approves the mandate with their passkey and gives you its mdt_ ID ...
    python agent/agent.py buy --shop https://shop.staging.securepaysg.me \
        --mandate mdt_... --goal "wireless mouse" --email jane@example.com \
        --name "Jane Tan" --address "1 Fusionopolis Way"

What `buy` does, as a shopper would:
1. reads the shop's catalogue (GET /api/products) and picks the cheapest product in stock
   that matches the goal (or the --sku you name). It never picks age-restricted goods: only
   the shopper can prove their age;
2. places the order (POST /api/agent/orders) and gets the order's SecurePay checkout;
3. reads the checkout (amount, currency) and signs a payment request with its own Ed25519
   key: mandate, checkout, amount, currency, time and a fresh nonce (docs/v2/AGENTIC.md);
4. sends it to SecurePay (POST /checkout/{session}/agent-pay) and prints the answer:
   paid, or refused with the mandate's reason.

The private key never leaves this machine; SecurePay keeps only the public key. The agent
is a plain script, not a language model: the goal is matched against product names. The
part that matters for payments, a key-signed request checked against a mandate, is the
same whatever decides what to buy.
"""
from __future__ import annotations

import argparse
import base64
import os
import re
import secrets
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

DEFAULT_KEY = Path(__file__).resolve().parent / "agent-key.pem"
PREFIX = "securepay-agent-payment/v1"
SESSION_RE = re.compile(r"/pay/(cs_[0-9A-Za-z]{24})$")


def b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def public_key(key: Ed25519PrivateKey) -> str:
    return b64url(key.public_key().public_bytes(serialization.Encoding.Raw,
                                                serialization.PublicFormat.Raw))


def load_key(path: Path) -> Ed25519PrivateKey:
    key = serialization.load_pem_private_key(path.read_bytes(), password=None)
    if not isinstance(key, Ed25519PrivateKey):
        sys.exit(f"{path} is not an Ed25519 key")
    return key


def keygen(args) -> None:
    path = Path(args.key)
    if path.exists() and not args.force:
        print(f"{path} already exists (use --force to replace it). Its public key:")
        print(public_key(load_key(path)))
        return
    key = Ed25519PrivateKey.generate()
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption())
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(pem)
    print(f"Private key saved to {path} (keep it secret).")
    print("Public key, for the shopper's account page (AI agents):")
    print(public_key(key))


def sign_request(key: Ed25519PrivateKey, mandate: str, session: str, amount: int,
                 currency: str) -> dict:
    signed_at, nonce = int(time.time()), secrets.token_urlsafe(18)
    payload = "\n".join([PREFIX, mandate, session, str(amount), currency, str(signed_at),
                         nonce]).encode()
    return {"mandate": mandate, "amount": amount, "currency": currency, "signed_at": signed_at,
            "nonce": nonce, "signature": b64url(key.sign(payload))}


def choose(products: list[dict], goal: str | None, sku: str | None) -> dict:
    if sku:
        match = [p for p in products if p["sku"] == sku]
    else:
        words = [w for w in re.findall(r"[a-z0-9]+", (goal or "").lower()) if len(w) > 2]
        match = [p for p in products
                 if all(w in f"{p['name']} {p.get('blurb', '')}".lower() for w in words)]
    match = [p for p in match if p["in_stock"] > 0 and not p["age_restricted"]]
    if not match:
        sys.exit("Nothing in the catalogue matches (in stock, not age-restricted).")
    return min(match, key=lambda p: p["price"])


def money(cents: int, currency: str) -> str:
    return f"S${cents / 100:,.2f}" if currency == "SGD" else f"{currency} {cents / 100:,.2f}"


def buy(args) -> int:
    key = load_key(Path(args.key))
    shop = args.shop.rstrip("/")
    with httpx.Client(timeout=20, headers={"User-Agent": "securepay-demo-agent/1"}) as http:
        products = http.get(f"{shop}/api/products").raise_for_status().json()["data"]
        product = choose(products, args.goal, args.sku)
        print(f"Chose {product['name']} ({product['sku']}) at "
              f"{money(product['price'], product['currency'])} x {args.quantity}.")
        r = http.post(f"{shop}/api/agent/orders", json={
            "items": [{"sku": product["sku"], "quantity": args.quantity}],
            "email": args.email, "full_name": args.name, "delivery_address": args.address})
        if r.status_code != 201:
            sys.exit(f"The shop refused the order: {r.text}")
        order = r.json()
        found = SESSION_RE.search(urlsplit(order["checkout_url"]).path)
        if not found:
            sys.exit(f"Unexpected checkout address: {order['checkout_url']}")
        session = found.group(1)
        gateway = "{0.scheme}://{0.netloc}".format(urlsplit(order["checkout_url"]))
        checkout = http.get(f"{gateway}/checkout/{session}").raise_for_status().json()
        print(f"Order {order['order']}: {money(checkout['amount'], checkout['currency'])} at "
              f"{checkout['merchant']['name']}. Signing the payment for mandate {args.mandate}.")
        body = sign_request(key, args.mandate, session, checkout["amount"], checkout["currency"])
        r = http.post(f"{gateway}/checkout/{session}/agent-pay", json=body)
    data = r.json()
    if r.status_code == 200:
        print(f"SecurePay: {data['status']} ({data['result']}), payment {data['reference']}.")
        return 0 if data["result"] == "approved" else 1
    error = data.get("error", {})
    print(f"SecurePay refused it ({r.status_code} {error.get('code')}): {error.get('message')}")
    return 2


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--key", default=str(DEFAULT_KEY), help="the agent's private key file")
    sub = parser.add_subparsers(dest="command", required=True)
    gen = sub.add_parser("keygen", help="make the agent's key pair and print the public key")
    gen.add_argument("--force", action="store_true")
    b = sub.add_parser("buy", help="order at the shop and pay under the mandate")
    b.add_argument("--shop", required=True, help="e.g. https://shop.staging.securepaysg.me")
    b.add_argument("--mandate", required=True, help="the mdt_ ID the shopper gave you")
    what = b.add_mutually_exclusive_group(required=True)
    what.add_argument("--goal", help='what to buy, e.g. "wireless mouse"')
    what.add_argument("--sku", help="an exact product, e.g. SPK-01")
    b.add_argument("--quantity", type=int, default=1)
    b.add_argument("--email", required=True)
    b.add_argument("--name", required=True)
    b.add_argument("--address", required=True)
    args = parser.parse_args(argv)
    if args.command == "keygen":
        keygen(args)
        return 0
    return buy(args)


if __name__ == "__main__":
    sys.exit(main())
