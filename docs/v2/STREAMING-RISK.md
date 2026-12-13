# Streaming risk (v2, Could)

Screening (`apps/risk/pipeline.py`) scores each payment on its
own, at the moment it is submitted, from counts of what came before it. It cannot see what
happens *after* it decides: the bank declining card after card from one network, one shop's
payments suddenly failing, a burst of refunds. Streaming risk watches that flow as it happens
and feeds what it sees back into screening.

## What it watches

| Pattern (rule) | Keyed by | Fires at | Effect | Stays open |
| --- | --- | --- | --- | --- |
| `ip_failed_burst` | network (IP hash) | 5 failed payments in 10 min | verification code | 60 min |
| `bin_failed_burst` | card range (BIN) | 10 failed payments in 10 min | verification code | 60 min |
| `merchant_decline_spike` | shop | 10 failed in 15 min **and** at least 50% of its attempts | verification code | 30 min |
| `merchant_refund_spike` | shop | 5 refunds in an hour **and** 3x its usual hourly rate (last 7 days) | alert only | 24 h |
| `merchant_dispute_burst` | shop | 3 chargebacks in 24 h | alert only | 24 h |

"Failed" is an issuer decline or a block (`payment.declined`, `payment.blocked`). Thresholds are my
defaults; each can be changed without code in `GATEWAY_RULES["STREAM_THRESHOLDS"]`
(`{"ip_failed_burst": 8}`). Test and live traffic are counted apart, so test payments never flag
a live one. Nothing stores a raw IP address: the key is the same keyed hash screening uses, and
analysts see `network #a1b2c3d4`.

## How it works

```
status change ──same transaction──> outbox (OutboxEvent, ordered by id)   ← the event log
                                          │ worker job stream_risk, every pass (~1 s)
                                          ▼
         StreamCursor (last id) ── read next 500, older than 2 s ──> per-minute StreamCounter
                                          │ upsert-add, same transaction as the cursor move
                                          ▼
                          evaluate the rules for the keys just touched
                                          │
                                          ▼
                      StreamSignal (open / extended / expired / cleared)
                                          │ open "verify" signals
                                          ▼
screening: DbRiskLists.lookup ──> ListHit(source="stream") ──> rules: reason stream_ip|bin|merchant
                                          ──> policy: Verify (a code by email), explained in plain words
```

- **The log.** The gateway already writes every status change to the outbox in the same
  transaction as the change (CONTRIBUTING rule 3); that is a durable, ordered event log. The
  processor reads it by id from a cursor, like a Kafka/Redpanda consumer group reading a topic.
- **Exactly once.** The cursor row is locked (`SKIP LOCKED`, so two workers never both read)
  and moved in the same transaction as the counters, so each event is counted once, even after
  a crash. On its very first run the cursor starts at the end of the log, so history is not replayed.
- **Late commits.** An id is taken when a row is inserted, not when it commits. The processor
  reads only events at least `STREAM_LAG_SECONDS` (2) old, so a transaction that took an earlier
  id but committed a moment later is not skipped. Worst case, an event from a transaction longer
  than 2 s is missed by the windows; it is a risk signal, not money, and screening's own
  per-attempt counts still see it.
- **Windows.** Per-minute counters in Postgres (`risk_streamcounter`, one upsert per batch); a
  sliding window is the sum of its minutes. Counters older than 8 days are deleted every minute.
- **Signals.** One open signal per rule and key: firing again extends it (`times_fired`). A
  `verify` signal works like a review-list entry that expires by itself; analysts can clear it
  early (audited, `risk.stream_signal_cleared`).
- **Latency.** A pattern is seen within about 1 to 3 seconds (the worker pass plus the 2 s lag),
  so the attempt after a card-testing burst is already asked for a code.

## Why not Redpanda (the roadmap's choice)

The roadmap named Redpanda (a Kafka-compatible broker). On our server it does not fit:

- The VM is an e2-medium with **4 GB of RAM shared by production, staging and their
  databases**. Redpanda's production guidance is about 2 GB of memory per core
  ([requirements](https://docs.redpanda.com/current/deploy/redpanda/manual/production/requirements/)),
  half the machine for one broker.
- It would be a **second source of truth**. Events would have to be written to Postgres and to
  the broker (a dual write that can disagree after a crash) or copied out of the outbox by yet
  another relay. Reading the outbox directly keeps one source and needs no new service.
- Our volume is small: the M4 sample was 1,010 orders over several nights. One indexed query
  per second handles thousands of events a second, far above that.

What we keep from the streaming design is the part that matters: an ordered, durable log, a
consumer cursor with exactly-once updates, windowed state, and detectors that act within
seconds. If volume ever needed it, the outbox could be published to Redpanda by a relay
(Debezium or a small publisher) and `apps/risk/stream.py`'s rules moved to a consumer
unchanged in meaning.

## Where to see it

- **Dashboard, Live risk** (fraud analysts and administrators): open signals, what was seen,
  the effect, when it ends, a Clear button; the processor's position (events read, waiting); the
  rules in words. `GET /internal/fraud/stream?mode=`, `POST /internal/fraud/stream/signals/{id}/clear`.
- **A payment's fraud decision**: reason `stream_ip`, `stream_bin` or `stream_merchant`, explained
  as "This network had a burst of failed payments just now" (merchants see only "Unusual
  activity from this network right now").

## Try it

On a laptop stack, pay five times from one browser with the declined test card
`4000 0000 0000 0002`, then once with `4242 4242 4242 4242`: the sixth payment asks for a
verification code, and Live risk shows the open signal. Clear it, and the next payment goes
straight through.

## Limits

- Rules are fixed patterns with thresholds, not a learned model. A natural next step is to feed
  stream counts (for example the shop's current failure rate) to the model as features, which
  needs a new feature schema and retraining (docs/v2/LEARNING-LOOP.md).
- Refund and chargeback signals only alert; they do not hold payouts.
- Signals are not yet sent as webhooks or emails; analysts see them on the dashboard.
