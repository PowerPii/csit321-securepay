"""SecurePay chaos drill: take a card network node down during real payments, and watch it heal.

Run it ON THE SERVER (it stops and starts a container), from the repository folder:

    export SECUREPAY_TEST_KEY=sp_test_...          # the demo shop's TEST key; never a live one
    python chaos/run.py --node issuer --down 60     # local stack (deploy/compose.yaml)
    python chaos/run.py --gateway https://gateway.staging.securepaysg.me --node issuer \\
        --compose "docker compose -p securepay-staging -f deploy/compose.prod.yaml -f deploy/compose.staging.yaml"

What happens (docs/v2/SELF-HEALING.md):

1. Background shoppers pay at a steady rate (real test payments through the hosted checkout,
   screened like any other), and each approved one is captured at once, as a shop would.
2. After --before seconds the node's container is stopped (`docker compose stop`): the bank
   (issuer), the switch, or the acquirer (the simulator itself). Payments keep coming.
3. After --down seconds it is started again. Payments keep coming for --after seconds.
4. The drill then waits until every payment has reached a final state and prints what
   happened to them. Nobody touches anything in between: what heals, heals by itself.

Open the dashboard's Network health page as an administrator to watch the incident open,
recover and resolve. The payments are labelled as a red-team run of background shoppers
(scenario chaos_<node>), so they also show on the Red team page; screening never sees that.

With --no-kill the drill sends the payments and prints the timeline, and you stop and start
the container yourself (for example `bash deploy/chaos.sh issuer 60` in another terminal).
Only httpx is needed (pip install httpx).
"""
from __future__ import annotations

import argparse
import importlib.util
import os
import random
import shlex
import subprocess  # nosec B404 - runs the operator's own docker compose command
import sys
import threading
import time
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

import httpx

# The red team's runner and shoppers, loaded under their own names (both files are run.py).
_REDTEAM = Path(__file__).resolve().parents[1] / "redteam"
sys.path.insert(0, str(_REDTEAM))
_spec = importlib.util.spec_from_file_location("redteam_run", _REDTEAM / "run.py")
redteam_run = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(redteam_run)
from scenarios import legit

Runner, error_code, session_id = redteam_run.Runner, redteam_run.error_code, redteam_run.session_id

SERVICES = {"issuer": "network-issuer", "switch": "network-switch", "acquirer": "simulator"}
FINAL = {"captured", "declined", "blocked", "cancelled", "expired", "verification_required"}
MAX_RATE = 1.5  # the merchant API allows 100 requests a minute per key; each payment is two


@dataclass
class Sent:
    """One shopper's payment in the drill. Never a card number: only what the API returns."""

    payment_id: str = ""
    phase: str = ""  # before, down, after
    submit: str = ""  # what the checkout said
    capture: str = ""  # what the capture call said, if it was approved
    final: str = ""  # the payment's status at the end


@dataclass
class Drill:
    node: str
    before: float
    down: float
    after: float
    sent: list[Sent] = field(default_factory=list)
    events: list[tuple[float, str]] = field(default_factory=list)

    def phase(self, t: float) -> str:
        if t < self.before:
            return "before"
        if t < self.before + self.down:
            return "down"
        return "after"


def plan_times(before: float, down: float, after: float, rate: float) -> list[float]:
    """When each payment starts, in seconds from the beginning: steady through all phases."""
    total = before + down + after
    gap = 1 / rate
    return [i * gap for i in range(int(total * rate))]


class ChaosRunner(Runner):
    def pay(self, attempt, record: Sent) -> None:
        headers = {"Idempotency-Key": str(uuid.uuid4()), "Red-Team-Run": self.run["id"],
                   "Red-Team-Kind": "legit", "Red-Team-Scenario": self.run["scenario"],
                   "Red-Team-Bot": attempt.bot}
        try:
            created = self.api.post("/v1/payments", headers=headers, json={
                "amount": attempt.amount, "currency": "SGD",
                "order_reference": f"CH-{uuid.uuid4().hex[:10]}",
                "return_url": self.return_url, "customer_email": attempt.email})
            if created.status_code != 201:
                record.submit = f"create {created.status_code} {error_code(created)}"
                return
            payment = created.json()
            record.payment_id = payment["id"]
            base = f"/checkout/{session_id(payment)}"
            shopper = {"Red-Team-Token": self.run["token"], "Red-Team-IP": attempt.ip}
            card = self.browser.post(f"{base}/card", headers=shopper, json={
                "number": attempt.card, "expiry_month": 12, "expiry_year": 2030, "cvc": "123",
                "privacy_consent": True})
            if card.status_code != 200:
                record.submit = f"card {card.status_code} {error_code(card)}"
                return
            paid = self.browser.post(f"{base}/submit", headers=shopper, json={})
            record.submit = (paid.json().get("status", "") if paid.status_code == 200
                             else f"submit {paid.status_code}")
            if record.submit == "authorised":
                captured = self.api.post(f"/v1/payments/{record.payment_id}/capture",
                                         headers={"Idempotency-Key": str(uuid.uuid4())},
                                         json={})
                record.capture = (captured.json().get("status", "") if captured.status_code
                                  in (200, 201) else f"{captured.status_code} "
                                  f"{error_code(captured)}")
        except httpx.HTTPError as exc:
            record.submit = record.submit or f"error {type(exc).__name__}"

    def status(self, payment_id: str) -> str:
        try:
            r = self.api.get(f"/v1/payments/{payment_id}")
        except httpx.HTTPError:
            return ""
        return r.json().get("status", "") if r.status_code == 200 else ""


def compose(command: str, action: str, service: str) -> None:
    args = [*shlex.split(command), action, service]
    print(f"  $ {' '.join(args)}")
    subprocess.run(args, check=True)  # nosec B603 - the operator's own command, no shell


def run_drill(runner: ChaosRunner, drill: Drill, rate: float, kill: str | None) -> None:
    rng = random.Random()  # nosec B311 - shoppers' traffic, not security
    times = plan_times(drill.before, drill.down, drill.after, rate)
    shoppers = legit(rng, runner.run["id"], len(times))
    drill.sent = [Sent() for _ in times]
    start = time.monotonic()
    lock = threading.Lock()

    def one(i: int) -> None:
        wait = start + times[i] - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        record = drill.sent[i]
        record.phase = drill.phase(time.monotonic() - start)
        runner.pay(shoppers[i], record)
        with lock:
            done = sum(1 for s in drill.sent if s.submit)
            if done % 10 == 0:
                print(f"  {done}/{len(times)} payments sent")

    def chaos() -> None:
        service = SERVICES[drill.node]
        time.sleep(max(0.0, start + drill.before - time.monotonic()))
        drill.events.append((time.monotonic() - start, f"{drill.node} down"))
        print(f"\n>>> Taking the {drill.node} down ({service}) for {drill.down:.0f} s")
        if kill:
            compose(kill, "stop", service)
        time.sleep(max(0.0, start + drill.before + drill.down - time.monotonic()))
        drill.events.append((time.monotonic() - start, f"{drill.node} back"))
        print(f"\n>>> Bringing the {drill.node} back")
        if kill:
            compose(kill, "start", service)

    killer = threading.Thread(target=chaos, daemon=True)
    killer.start()
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(one, range(len(times))))
    killer.join()


def wait_until_final(runner: ChaosRunner, drill: Drill, timeout: float) -> float:
    """Poll every payment until all are final. Returns the seconds it took."""
    start = time.monotonic()
    pending = [s for s in drill.sent if s.payment_id]
    while pending and time.monotonic() - start < timeout:
        for s in pending:
            s.final = runner.status(s.payment_id)
        pending = [s for s in pending if s.final not in FINAL]
        if pending:
            print(f"  {len(pending)} payment(s) not final yet "
                  f"({', '.join(sorted({s.final or '?' for s in pending}))})")
            time.sleep(5)
    return time.monotonic() - start


def report(drill: Drill, settle_seconds: float) -> int:
    print("\nTimeline")
    for t, what in drill.events:
        print(f"  +{t:5.0f} s  {what}")
    print("\nPhase    Checkout said            Capture       Final status          Count")
    counts = Counter((s.phase, s.submit, s.capture or "-", s.final or "?") for s in drill.sent)
    for (phase, submit, capture, final), n in sorted(counts.items()):
        print(f"  {phase:7s} {submit:24s} {capture:13s} {final:21s} {n}")
    stuck = [s for s in drill.sent if s.payment_id and s.final not in FINAL]
    print(f"\n{len(drill.sent)} payments; every one final: {'YES' if not stuck else 'NO'}"
          f" (waited {settle_seconds:.0f} s after the drill)")
    if stuck:
        for s in stuck[:10]:
            print(f"  still {s.final or 'unknown'}: {s.payment_id}")
    print("See the dashboard's Network health page for the incident and how long it took to heal.")
    return 0 if not stuck else 1


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--gateway", default=os.environ.get("GATEWAY_URL",
                                                            "https://gateway.localhost"))
    parser.add_argument("--node", choices=sorted(SERVICES), default="issuer")
    parser.add_argument("--before", type=float, default=15, help="seconds of normal traffic")
    parser.add_argument("--down", type=float, default=60, help="seconds the node is down")
    parser.add_argument("--after", type=float, default=30, help="seconds of traffic after")
    parser.add_argument("--rate", type=float, default=0.7, help="payments a second (max 1.5)")
    parser.add_argument("--compose", default="docker compose -f deploy/compose.yaml",
                        help="the docker compose command for this stack")
    parser.add_argument("--no-kill", action="store_true",
                        help="only send payments; stop and start the node yourself")
    parser.add_argument("--settle", type=float, default=300,
                        help="most seconds to wait for every payment to be final")
    parser.add_argument("--ca", default=os.environ.get("CADDY_ROOT_CA"),
                        help="CA bundle for a local gateway with Caddy's own certificate")
    args = parser.parse_args(argv)

    key = os.environ.get("SECUREPAY_TEST_KEY", "")
    if not key.startswith("sp_test_"):
        print("Set SECUREPAY_TEST_KEY to the demo shop's TEST key (sp_test_...).")
        return 2
    rate = max(0.1, min(args.rate, MAX_RATE))
    runner = ChaosRunner(args.gateway, key, args.ca or True)
    drill = Drill(args.node, max(0, args.before), max(5, args.down), max(0, args.after))
    run = runner.start(f"chaos_{args.node}", f"Chaos drill: {args.node} down "
                                             f"{drill.down:.0f} s")
    total = drill.before + drill.down + drill.after
    print(f"Run {run['id']}: {int(total * rate)} payments at {rate}/s over {total:.0f} s; "
          f"the {args.node} goes down at +{drill.before:.0f} s for {drill.down:.0f} s.")
    try:
        run_drill(runner, drill, rate, None if args.no_kill else args.compose)
    except KeyboardInterrupt:
        print("Stopped.")
        if not args.no_kill:
            compose(args.compose, "start", SERVICES[args.node])  # never leave it down
    finally:
        runner.end()
    print("\nWaiting for every payment to reach a final state...")
    return report(drill, wait_until_final(runner, drill, args.settle))


if __name__ == "__main__":
    sys.exit(main())
