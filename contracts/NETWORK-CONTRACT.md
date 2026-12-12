# SecurePay Network contract (v2, Sprints 1 to 3)

v1 had one simulator that "stood in for the card network and issuer" (SIMULATOR-CONTRACT.md
section 1). In v2 that stand-in is split into the three parties a real card payment crosses,
so the demo can show where a decision is made and how long each hop took:

```
gateway --HTTPS /sim/authorise--> acquirer --0100--> switch --0100--> issuer
                                  (simulator)        ("SecurePay       ("SecurePay
                                                      Switch")          Bank")
gateway <---- signed operation --  acquirer <--0110-- switch <--0110-- issuer
```

The gateway-to-simulator contract does not change: the gateway still calls `/sim/authorise`,
`/sim/capture`, `/sim/cancel` and `/sim/refund` with the same bodies and gets the same signed
operation record, which now also carries a `network` object (section 5). Slice 1 sent
authorisations over the network; slice 2 sends capture, cancel and refund too (section 7),
and the staff dashboard shows each operation's path (section 8).

| File | What it holds |
| --- | --- |
| `contracts/NETWORK-CONTRACT.md` | This file |
| `simulator/apps/network/iso.py` | Message types, data elements and response codes |
| `contracts/schemas/simulator-operation.schema.json` | `network` and `$defs/Network` |

## 1. Roles

| Node | Container (Compose) | `SIM_ROLE` | What it does |
| --- | --- | --- | --- |
| Acquirer | `simulator` | `acquirer` | The `/sim` API for the gateway. Builds the 0100, sends it to the switch, records the 0110 with its ledger hold, as in v1. The only node with a database. |
| Switch | `network-switch` | `switch` | Routes an authorisation by the card's first digit: 4 (Visa), 5 or 2 (Mastercard) go to the issuer, anything else is answered `15`. A capture, cancel or refund has no card number and goes to the issuer of the authorisation its DE 90 names; one without a valid DE 90 is answered `15`. |
| Issuer | `network-issuer` | `issuer` | Holds the cardholder accounts and approves or declines. For the test cards of SIMULATOR-CONTRACT.md section 5 it keeps no state, so every v1 test card behaves the same. Its own virtual cards (section 9) are kept in the simulator database. Since v2 chargebacks it also starts messages, through the switch, to the acquirer (section 12). |

All three run the same simulator image. `SIM_ROLE=all` (the default, used by local runs and
every test) runs the three nodes in one process and they call each other directly.

## 2. Messages

ISO 8583 vocabulary carried as JSON, so a trace reads without a decoder:

```json
{"mti": "0100", "fields": {"2": "4242424242424242", "3": "000000", "4": "000000004590", "11": "318204", ...}}
```

| MTI | Meaning |
| --- | --- |
| `0100` / `0110` | Authorisation request / response |
| `0220` / `0230` | Capture: completion advice for an earlier authorisation |
| `0400` / `0410` | Cancel: reversal of an earlier authorisation (releases the hold) |
| `0200` / `0210` | Refund: financial request with processing code `200000` |

| DE | Name | In | Notes |
| --- | --- | --- | --- |
| 2 | Primary account number | 0100 | Never echoed in the 0110, never stored, never in a trace |
| 3 | Processing code | both | `000000` purchase, `200000` refund |
| 4 | Amount | both | 12 digits, cents |
| 7 | Transmission time | both | `MMDDhhmmss` UTC |
| 11 | System trace audit number (STAN) | both | 6 random digits per request |
| 14 | Expiry | 0100 | `YYMM` |
| 32 | Acquirer ID | both | `SPACQ01` |
| 37 | Retrieval reference number (RRN) | both | 12 characters, 0-9 A-Z |
| 38 | Authorisation code | 0110 | 6 characters, approvals only |
| 39 | Response code | 0110 | Section 6 |
| 41 | Terminal ID | both | `SPGW0001` (the gateway) |
| 42 | Card acceptor ID | both | Last 15 characters of the gateway merchant ID |
| 43 | Card acceptor name | 0100, v2 bank sandbox | The shop's name (up to 40 characters) when `/sim/authorise` had `merchant_name`; the cardholder's bank statement shows it (section 11) |
| 48 | Additional data | 0100, v2 3-D Secure only | `3DS2` + ECI (2) + `three_ds_id` (28) + CAVV (28): the bank's proof that the cardholder passed its challenge (section 10) |
| 49 | Currency | both | `702` (SGD) |
| 90 | Original data | follow-ups | `0100` + the authorisation's STAN + RRN (22 characters; our short form of ISO's 42) |

The security code (CVC) never leaves the acquirer: there is no data element for it.

## 3. Security

- Every message between nodes is signed: `Network-Signature: t=<unix seconds>,v1=<hex
  HMAC-SHA256>` over `"<t>." + raw body`, both ways. A node refuses an unsigned or stale
  (over 5 minutes) request with a bare `401`, and the sender treats an unsigned reply as no
  reply at all (an approval nobody signed is not an approval).
- The key is SHA-256 of `"network|" + simulator_signing_secret`, so no new secret file is
  needed, and a signed simulator reply can never pass as a network message.
- The switch and the issuer are only on the private `simulator` Docker network: no published
  port. The one Caddy route is v2's online banking: `bank.<domain>/api/*` reaches only the
  issuer's `/bank/api/*` (section 11), never `/net/*`. Messages there are plain HTTP (signed, not encrypted). This is
  acceptable only because the network carries test card numbers; TLS between the nodes is a
  follow-up if it ever carries anything else.
- The switch has no database. The issuer reads and writes only its issued cards (section 9)
  and the bank's personal accounts (section 11), in the simulator database.

## 4. Transport and timeouts

| Setting | Default | Meaning |
| --- | --- | --- |
| `SIM_ROLE` | `all` | `all`, `acquirer`, `switch` or `issuer`; decides which routes the container serves (`/sim/*` or `/net/switch` or `/net/issuer` and `/bank/api/*`) |
| `TRUSTED_PROXY_HOPS` | `0` | v2 online banking: proxies in front of the issuer that write X-Forwarded-For (1 locally and in production, 2 on staging) |
| `SIM_SWITCH_URL` | empty | Where the acquirer sends a 0100. Empty = in-process |
| `SIM_ISSUER_URL` | empty | Where the switch sends a 0100. Empty = in-process |
| `SIM_NETWORK_TIMEOUT` | `3` | Seconds per hop, well inside the gateway's 10 s reply timeout |
| `SIM_PROBE_SECONDS` | `5` | v2 self-healing: how long a node that stopped answering is left alone before the next try (section 14) |
| `SIM_STANDIN_LIMIT` | `10000` | v2: the most the switch approves for a down issuer, in minor units (S$100.00) |
| `SIM_STANDIN_PER_CARD` | `2` | v2: stand-in approvals per card in 24 hours |

A node that cannot be reached, times out, or replies without a valid signature is answered
`91` (issuer unavailable) by the node before it. The acquirer records that as a decline, so
the gateway gets a normal signed `200 declined` with `decline_reason: issuer_unavailable`,
never a hang. v2 self-healing changes what happens next (section 14): the switch may approve
in the issuer's place, and a capture, cancel or refund is held instead of declined.

## 5. The `network` object on an operation

Set on every operation that crossed the network. `null` for `no_record`, for a capture,
cancel or refund the acquirer declined on its own rules (it is never sent), and for records
made before v2.

```json
"network": {
  "stan": "318204", "rrn": "K7Q2M9X4B1TZ", "auth_code": "A1B2C3",
  "response_code": "00", "response_text": "Approved",
  "trace": [
    {"node": "acquirer", "mti_in": "0100", "mti_out": "0110", "response_code": "00", "elapsed_ms": 4},
    {"node": "switch",   "mti_in": "0100", "mti_out": "0110", "response_code": "00", "elapsed_ms": 3},
    {"node": "issuer",   "mti_in": "0100", "mti_out": "0110", "response_code": "00", "elapsed_ms": 1}
  ]
}
```

One hop per node the message reached, acquirer first. Each hop's `elapsed_ms` includes the
hops after it. A trace never contains the card number. `auth_code` is set on approved
authorisations only; follow-ups have their own STAN and RRN.

## 6. Response codes

| DE 39 | Meaning | Who answers it | `decline_reason` |
| --- | --- | --- | --- |
| `00` | Approved | Issuer | (approved) |
| `05` | Do not honour | Issuer (generic decline and unknown cards) | `card_declined` |
| `51` | Insufficient funds | Issuer | `insufficient_funds` |
| `54` | Expired card | Issuer | `expired_card` |
| `15` | No such issuer | Switch (card not 4, 5 or 2) | `card_declined` |
| `14` | Invalid card number | Issuer (a number in its range that it never issued, section 9) | `card_declined` |
| `61` | Exceeds amount limit | Issuer (over an issued card's spending limit) | `insufficient_funds` |
| `62` | Restricted card | Issuer (issued card cancelled, or single-use and used) | `card_declined` |
| `91` | Issuer unavailable | Switch or acquirer (next node unreachable) | `issuer_unavailable` |
| `96` | System malfunction | Any node (malformed message) | `issuer_unavailable` |

The lost-response, slow and lost-request test cards keep their v1 behaviour: the issuer
approves the first two (`00`) and the acquirer then loses or delays its reply to the gateway;
the lost-request card is dropped by the acquirer before it reaches the network.

The gateway treats every simulator decline as `card_declined` for the merchant, so the new
`issuer_unavailable` reason needs no gateway change.

## 7. Capture, cancel and refund (slice 2)

The acquirer keeps the v1 rules (SIMULATOR-CONTRACT.md section 4): an authorisation must be
open to capture or cancel, a capture cannot exceed the authorised amount, refunds cannot
exceed the captured amount. In order, with the authorisation row locked:

1. The acquirer checks its own rules. A failure is declined at once with the v1 reason and
   no network message (`network: null`), as a real acquirer would not send it.
2. Otherwise it sends the follow-up (`0220`, `0400` or `0200`) with DE 90 pointing at the
   authorisation. The issuer accepts any well-formed follow-up (`00`); a malformed DE 90 is
   `96`.
3. `00` is recorded as approved with its ledger posting. Anything else, including an
   unreachable network (`91`), is declined with `issuer_unavailable`, and the authorisation
   and the ledger are left as they were, so the gateway can try again with a new operation.

An authorisation recorded before v2 has no STAN or RRN to point at, so its capture, cancel
or refund is decided by the acquirer alone, as in v1 (`network: null`).

The row lock is held for the network round trip, at most `SIM_NETWORK_TIMEOUT` per hop. It
covers only that one authorisation, and it is what keeps a capture and a cancel at the same
moment from both succeeding.

## 8. In the staff dashboard

The gateway already keeps every answered operation's signed reply as evidence
(`payments.Operation.evidence_body`). `GET /internal/payments/{id}` reads the `network`
object from it and returns it on each operation (`operations[].network`, the known fields
only; anything malformed is `null`). The payment detail page shows a "Card network" section:
for each operation, the response code and text, the authorisation code, STAN and RRN, and
the path Acquirer, SecurePay Switch, SecurePay Bank with the message types and milliseconds
at each node. Nothing new is stored on the gateway.

## 9. Issued cards (v2 issuing)

SecurePay Bank also issues its own virtual cards, which merchants make through the gateway
(`POST /v1/issuing/cards`, API-CONTRACT.md section 3; `docs/v2/ISSUING.md`).

| | |
| --- | --- |
| Range | `4571 20xx xxxx xxxx`: 16-digit, Luhn-valid Visa numbers. The switch routes them to the issuer like any 4 card |
| Expiry | The month made, 3 years on |
| Stored | `apps/issuing` (simulator database): a keyed SHA-256 of the number (key from `simulator_signing_secret`), the last 4 digits, expiry, limit, spent and status. Never the number or security code |
| Card management | `POST /sim/issuing/cards`, `GET /sim/issuing/cards/{card_id}`, `POST /sim/issuing/cards/{card_id}/cancel`, on the simulator API with the gateway's key, every reply signed. Only the create reply carries `number` and `cvc`. The same `card_id` again answers `200` without them, and with a different body `409 card_id_conflict` |

The issuer answers a `0100` on a number in its range, in this order:

1. Not a card it issued: `14`.
2. DE 14 is not the card's own expiry, or it has passed: `54`.
3. Cancelled, or single use and already used: `62`.
4. DE 4 is more than the limit minus what is spent: `61`.
5. Otherwise `00`. The amount counts as spent, and a single-use card is now used.

Each answer is stored with the card's STAN and RRN. On the follow-ups:

- **Cancel (`0400`)**: the amount (less anything captured) is no longer spent, and a used
  single-use card is active again.
- **Capture (`0220`)** for less than the authorisation: the difference is no longer spent.
- **Refund (`0200`)**: no change to the limit, as with a real card's spending controls.

Follow-ups for authorisations it declined, or for cards it did not issue, change nothing.

## 10. 3-D Secure (v2)

When screening asks for a check, the gateway first asks the card's bank to authenticate the
payment (`docs/v2/THREE-DS.md`). SecurePay Bank's access control server (ACS) is
`apps/threeds` in the simulator, on the simulator API with the gateway's key; every reply is
signed.

| | |
| --- | --- |
| Enrolled | Issued cards (`4571 20`), `4000 0000 0000 3220`, the demo range `4000 3220` and (v2 bank sandbox) debit cards of personal accounts (`4571 30`, section 11). Any other card is `not_enrolled`, and the gateway uses its own email code or passkey |
| Start | `POST /sim/3ds/authenticate {payment_id, merchant_id, amount, card{number, expiry_month, expiry_year}}`: a `pending` challenge. One per payment; the same payment again gets the same challenge |
| Code | Six digits, derived from the challenge ID with the bank's key (from `simulator_signing_secret`), so it is never stored. The bank "texts" it; with no phone in the simulator, a pending challenge carries it as `test_code` (`delivery: simulated_text`). For a debit card of a personal account the text goes to the bank app's inbox instead (`delivery: bank_app`, no `test_code`), and `merchant_name`, if sent, names the shop in it |
| Answer | `POST /sim/3ds/{three_ds_id}/challenge {code}`: right, `authenticated` (transStatus `Y`), ECI `05` and a CAVV, a keyed MAC of the challenge, the card's hash and the amount (28 base64 characters). Three wrong codes: `failed` (`N`). After 10 minutes: `expired` |
| Stored | A keyed hash of the card number, the last 4 digits, the amount, the status and the attempts. Never the number or the code |

The authorisation carries the proof: `/sim/authorise` takes an optional
`authentication {three_ds_id, eci, cavv}`, and the acquirer puts it in DE 48. Before any
other check, the issuer answers `05` if DE 48 is there and is not a proof it made for this
card and amount, or if that proof was already used. A good proof is used up. The operation's
`network` then has `three_ds {three_ds_id, eci}` (never the CAVV). A 0100 with no DE 48 is
decided as before, so a card that is enrolled can still be paid without a challenge.

## 11. Debit cards of personal accounts (v2 bank sandbox)

Shoppers can open a personal account on SecurePay Bank's own site (`docs/v2/BANK.md`). Each
account has S$1,000 of sandbox money to start with and one Visa debit card.

| | |
| --- | --- |
| Range | `4571 30xx xxxx xxxx`: 16-digit, Luhn-valid Visa numbers. The switch routes them to the issuer like any 4 card |
| Number and security code | Derived from the account ID with the bank's key (from `simulator_signing_secret`), never stored. The bank keeps a keyed SHA-256 of the number to find the account, and the last 4 digits. The signed-in account holder sees the number after typing the password again |
| Expiry | The month opened, 4 years on |

The issuer answers a `0100` on a number in this range, after the 3-D Secure check, in this
order:

1. No account has this card: `14`.
2. DE 14 is not the card's own expiry, or it has passed: `54`.
3. DE 4 is more than the available balance (posted balance less amounts on hold): `51`.
4. Otherwise `00`, and the amount is held: a `pending` card payment on the statement, named
   after DE 43 (or the acceptor ID in DE 42 without it), stored with the STAN and RRN.

On the follow-ups, found through DE 90:

- **Capture (`0220`)**: the captured amount is taken from the balance and the payment is
  `posted`; the rest of the hold is released.
- **Cancel (`0400`)**: the hold is released (`cancelled`).
- **Refund (`0200`)**: the amount is credited back as a posted `card_refund`. The same refund
  message again (its own STAN and RRN) is not a second credit.

Holds have no expiry in the sandbox: the gateway cancels an authorisation it does not capture
within 7 days, which releases the hold.

## 12. Chargebacks (v2)

A cardholder can dispute a posted payment of their debit card at SecurePay Bank
(`docs/v2/CHARGEBACKS.md`). The issuer then starts messages of its own, so the network now
carries traffic in both directions. As in ISO 8583, the last digit of the MTI says who
started the message (`0` acquirer, `2` issuer), and the switch routes on it: a `0422` or
`0622` goes to the acquirer (`SIM_ACQUIRER_URL`, its `net/acquirer` endpoint), a `0620` to
the issuer like a follow-up. All three point at the authorisation through DE 90 and carry
the bank's case in DE 48 (two letters, then the 10-character case ID).

| MTI | From, to | DE 48 | Other fields | Meaning |
| --- | --- | --- | --- | --- |
| `0422` / `0432` | issuer to acquirer | `CB` + case | DE 4 amount, DE 25 reason code | Chargeback: the bank takes the amount back from the merchant |
| `0620` / `0630` | acquirer to issuer | `AC` + case | | The merchant accepts: the cardholder keeps the money |
| `0620` / `0630` | acquirer to issuer | `RP` + case | DE 72 the merchant's evidence (up to 1,000 characters) | Representment: the merchant challenges |
| `0622` / `0632` | issuer to acquirer | `WN` or `LS` + case | | After a challenge: the merchant won (the money goes back to it) or lost |

DE 25 (message reason code) carries the cardholder's reason as a Visa-style code:
`1040` fraud (10.4), `1301` not received (13.1), `1303` not as described (13.3).

The acquirer answers a `0422` with `00` (recorded, or the same case again), `25` (no
approved authorisation with that STAN and RRN: a v1 payment, or another acquirer's), or `05`
(not captured, already disputed, or more than was captured less refunds). The issuer only
sends a chargeback once it has the `00`; anything else and the cardholder's dispute is not
opened. The acquirer refuses a refund of a charged-back authorisation (`declined`,
`authorisation_disputed`), because the bank already gave the money back.

**Liability shift.** The issuer does not raise a fraud chargeback (`1040`) on a payment that
was approved with its own 3-D Secure proof in DE 48 (section 10): the cardholder proved it
was them. Other reasons are still allowed.

## 13. Network tokens (v2)

SecurePay Bank is also the network's **token service** (`docs/v2/NETWORK-TOKENS.md`). A
shopper saves a card once; the bank gives back a token: a second card number, in its own
range, that works only from one device and only with a fresh cryptogram for each payment.

**Token ranges.** A Visa card gets a token in `4895 37`, a Mastercard one in `5229 93`, so
the switch routes a token like the card it stands for (section 2). 16 digits, Luhn-valid.

**Token management (`0300` / `0310`).** The acquirer's `/sim/tokens` API turns each call into
a `0300` and sends it to the switch, which routes every `0300` to the bank. The request is in
DE 48:

| DE 48 of the `0300` | Other fields | `0310` DE 48 when `00` | Meaning |
| --- | --- | --- | --- |
| `TR` + device ID (64 hex) | DE 2 card number, DE 14 expiry | `TR` + token reference (28) + token's last four + token expiry (YYMM) | Make a token for this card and device. One active token per card and device: asking again gives the same one |
| `TC` + device ID + token reference | DE 4 amount, DE 42 shop | `TC` + token number (16) + expiry (YYMM) + cryptogram (28) | A one-time cryptogram for this amount and shop, valid 10 minutes |
| `TD` + device ID + token reference | | `TD` + token reference | Delete the token |

The device ID is the SHA-256 of the shopper's passkey credential ID: the bank never sees
the passkey. A cryptogram or a delete for another device's token is `05`.

Before it makes a token the bank checks the card as for a payment, without an amount: `14`
unknown (an issued or debit card it never made, or a number in a token range), `54`
expired, `62` a cancelled issued card, `05` a card it declines (`4000 0000 0000 0002`).

**Paying with a token.** The `0100` carries the token in DE 2, the token's expiry in DE 14,
and `TKC1` + the cryptogram in DE 48 instead of a 3-D Secure proof. The bank checks, in
order: known token (`14`), not deleted (`62`), expiry (`54`), and a cryptogram it made for
this token, this DE 4 amount and this DE 42 shop, unused and less than 10 minutes old
(`05`). A good cryptogram is used up. The bank then puts the real card number and expiry in
DE 2 and DE 14, drops DE 48, and decides exactly as if the card had been typed in: every
rule of sections 5 to 12 applies to the real card. The `0110` echoes the request, so the
card number never travels back.

The acquirer records the token's last four as the operation's card, and adds
`network.network_token: {token_last4}` to the operation (never the token number or the
cryptogram). The bank keeps the card and token numbers encrypted together (AES-256-GCM, the
token reference as associated data) and finds a token by a keyed hash of its number.

## 14. Self-healing (v2)

Nodes fail. The network keeps payments moving while one is down and puts everything right
when it is back, with no person involved (`docs/v2/SELF-HEALING.md`). The switch and the
acquirer keep this state in the simulator database (`apps/resilience`).

**Links that notice.** The acquirer watches its link to the switch, the switch its link to
the issuer. The first failure (no connection, timeout, bad signature) marks the link
`down`. For `SIM_PROBE_SECONDS` after that the node does not try at all, so a payment is
answered at once instead of after a 3 s timeout. The first message after that is the probe;
if it gets through, the link is `up` again.

**Stand-in (the switch).** While the issuer is down the switch answers a `0100` itself, as
card networks do (Visa calls it Stand-In Processing). It approves (`00`, with its own DE 38)
only when all of these hold, otherwise it answers as below:

| Check | If not |
| --- | --- |
| No DE 48 (no 3-D Secure proof, no network-token cryptogram: only the bank can check those) | `91` |
| DE 4 at most `SIM_STANDIN_LIMIT` | `91` |
| Card number passes Luhn | `14` |
| DE 14 not in the past | `54` |
| Fewer than `SIM_STANDIN_PER_CARD` stand-in approvals for this card in 24 hours | `91` |

The switch's hop says `"stand_in": true` and the acquirer adds `network.stand_in: true` to
the operation. The switch keeps a **`0120` stand-in advice** for the bank: the `0100`'s
fields plus its DE 38 and DE 39. When the bank gets it, it records the payment as if it had
approved it: a hold on a debit card's account (even past the balance: the money is owed),
or the amount on an issued card's spend. Once only, by DE 11 + DE 37. Answer `0130`.

**Store and forward.** A `0220`, `0400` or `0200` that cannot reach the next node is
accepted (`00`), held and delivered later; the holding node's hop says `"stored": true`
and the operation gets `network.stored: true`. Held messages go out oldest first, one
sender per link at a time. While anything is held for a link, a new follow-up queues behind
it even if the link is up, so the bank always sees an authorisation (or its `0120`) before
the capture that points at it. A node delivers what it holds whenever a message finds the
link up, and on every echo test.

Held messages are sealed with AES-256-GCM (a key derived from the signing secret, the
link, DE 11 and DE 37 as associated data): a `0120` carries the card number. The row keeps
only a keyed hash of the card, for the stand-in limit.

**Echo test (`0800` / `0810`, DE 70 `301`).** The acquirer sends one to the switch, which
tests the issuer the same way (always, even if marked down) and answers `00` if the issuer
replied, `91` if not. The switch's `0810` adds DE 48 `SF` + messages it holds for the issuer
(6 digits) + the age of the oldest in seconds (6 digits). The gateway's watchdog runs it
every few seconds through `GET /sim/network/health` (signed), which reports each node as
`up`, `down` or `unknown` (the issuer, when the switch is down), what the acquirer and the
switch hold, and the stand-in approvals of the last hour.

