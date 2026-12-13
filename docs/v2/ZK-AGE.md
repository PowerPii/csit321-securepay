# Privacy tech: prove "18 or over" without a birth date (v2, Sprint 3)

A shop that sells age-restricted goods needs to know that the shopper is old enough. It
does not need to know the shopper's date of birth, and neither does SecurePay. With this
feature the shopper's bank answers the question with a **zero-knowledge proof**. The shop
and the gateway learn one fact, "old enough", and nothing else.

Demo story: in the demo shop, buy **Night Circuit (M18 game code)**. The checkout asks
"Are you 18 or over?" and sends you to Kopi Bank. You press **Prove it**. Your browser
makes the proof in about a second, and you are back at checkout with the card form open.
A Kopi Bank account whose date of birth makes it 17 cannot make the proof, and the
bank says so.

## How it works

```
Shop ── POST /v1/payments {minimum_age: 18} ──▶ Gateway
Checkout page: "Are you 18 or over?"  ──link (#request)──▶  bank.<domain>/prove-age
                                                            signed-in shopper presses Prove it
                                                            bank API: birth, salt, signed commitment
                                                            browser: Groth16 proof (snarkjs)
Checkout page  ◀──redirect (#age_proof=proof, credential)──
Gateway: check the bank's signature, the public signals and the proof → age_verified_at
```

1. **The merchant asks.** `POST /v1/payments` takes an optional `minimum_age` (13 to 30).
   The payment then shows `age_check: {minimum_age, status: required|verified,
   verified_at}`. Checkout refuses to submit until the check is done (`409
   age_check_required`), for typed-in and saved cards alike.
2. **The checkout links to the bank.** The link's `#fragment` carries the request: the
   shop's name, the minimum age, the **cutoff** (the latest birth date that is old enough,
   `yyyymmdd`, today in Singapore minus N years) and the payment's **challenge**. The
   challenge is an HMAC of the payment ID below the BN254 field size, so a proof made for
   one payment cannot be used for another. A fragment never reaches a server log.
3. **The bank's page makes the proof.** Kopi Bank knows the account holder's birth
   date. In the sandbox the holder enters it once, at sign-up or on the Prove page; a real
   bank checks it at account opening. The bank's API (`POST /bank/api/age-credential`)
   gives its own page three things:
   - the birth date;
   - a fresh random salt;
   - a credential `{"object": "age_credential", "commitment": Poseidon(birth, salt), ...}`
     signed by the bank (HMAC-SHA256 with the simulator signing secret, `t=...,v1=...`).

   The page runs snarkjs in the browser (single-threaded, `wasm-unsafe-eval` allowed in the
   bank's CSP) and sends back only the proof, the public signals, the credential and its
   signature. The redirect target must be a checkout page on the same domain
   (`gateway.<domain>/pay/cs_...`, or localhost while developing).
4. **The gateway checks** (`gateway/apps/agecheck`):
   - the bank's signature is good and less than 10 minutes old;
   - the credential is an age credential;
   - the proof's commitment is the signed one;
   - the challenge is this payment's;
   - the proved cutoff is on or before today's cutoff;
   - the Groth16 proof verifies.

   Then it sets `age_verified_at` and audits `payment.age_verified` (minimum age and method
   only). A refused proof is audited as `payment.age_proof_rejected` with a reason code.
   Five refusals lock the check for that payment.

What each party learns:

| Party | Learns |
| --- | --- |
| Shop | the order needed 18+, and that it was proved |
| Gateway | the same, plus a commitment and a proof (no birth date) |
| Bank | that its customer proved their age to some shop (from its own page) |

A new salt each time means two proofs from the same person carry different commitments,
so shops cannot link them.

## The circuit

`zk/over18.circom` (circom 2, circomlib). It has 343 non-linear constraints and three
public signals: `commitment`, `cutoff` and `challenge`. Private inputs are `birth` and
`salt`. It proves:

- `Poseidon(birth, salt) == commitment`;
- `birth < 10^8` and `cutoff < 10^8`, so the comparison cannot wrap around in the field;
- `birth <= cutoff` (`yyyymmdd` numbers compare like dates);
- a constraint on `challenge` that binds it to the proof.

The bank computes the same Poseidon in Python (`simulator/apps/bank/poseidon.py`, with
circomlib's constants). The gateway verifies in pure Python with py_ecc
(`gateway/apps/agecheck/groth16.py`), taking about 0.5 to 0.8 s. Before any curve
arithmetic it checks that every number is in range, every point is on its curve, and G2
points are in the right subgroup.

## Trusted setup and rebuilding

Groth16 needs a trusted setup. `zk/build.sh` (`cd zk && npm ci && ./build.sh`) runs one:

1. It compiles the circuit.
2. It runs a fresh powers-of-tau phase 1 (2^11) and one phase-2 contribution, each from
   64 random bytes that are thrown away.
3. It writes these files:
   - `frontend/bank/public/zk/age.wasm` and `age.zkey`, for the bank's page;
   - `gateway/apps/agecheck/verification_key.json`, for the gateway;
   - `gateway/apps/agecheck/test_vector.json`, a known-good proof for the tests;
   - `simulator/apps/bank/poseidon_t3.json`, the Poseidon constants;
   - `zk/SHA256SUMS`.

Running it again makes new keys, so the bank files and the gateway key must ship
together, in one PR.

**Limit:** this is a single-party ceremony. Whoever runs it could in principle keep the
"toxic waste" and forge proofs. That is fine for a sandbox. A real deployment would use a
public phase-1 ceremony (such as the Hermez/Polygon powers of tau) and several independent
phase-2 contributors.

## Other limits

- The bank sandbox lets a holder enter their own birth date once. A real bank verifies
  identity first.
- The credential is signed with the simulator's shared HMAC secret, so the gateway could
  also forge one. A real issuer would sign with a public-key signature (for example EdDSA
  on Baby Jubjub, checked inside the circuit), so nobody but the bank could.
- Only Kopi Bank accounts can prove their age. Other test cards cannot buy the M18
  game.

## See also

- [CONFIDENTIAL-COMPUTING.md](CONFIDENTIAL-COMPUTING.md): the next privacy step, a design note on running the card vault and fraud scoring inside hardware enclaves so data is protected while in use.
