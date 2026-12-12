#!/usr/bin/env bash
# v2 self-healing (docs/v2/SELF-HEALING.md): take one card network node down for a while,
# then bring it back. Nothing else: the network and the gateway heal by themselves.
#
#   bash deploy/chaos.sh issuer 60              # local stack
#   P="docker compose -p securepay-staging -f deploy/compose.prod.yaml -f deploy/compose.staging.yaml" \
#     bash deploy/chaos.sh issuer 60            # staging
#
# Nodes: issuer (SecurePay Bank), switch, acquirer (the simulator). Never in production.
set -euo pipefail
node="${1:-}"
seconds="${2:-60}"
case "$node" in
  issuer) svc=network-issuer ;;
  switch) svc=network-switch ;;
  acquirer) svc=simulator ;;
  *) echo "usage: bash deploy/chaos.sh issuer|switch|acquirer [seconds]" >&2; exit 2 ;;
esac
[[ "$seconds" =~ ^[0-9]+$ ]] || { echo "seconds must be a number" >&2; exit 2; }
cd "$(dirname "$0")/.."
read -r -a P <<< "${P:-docker compose -f deploy/compose.yaml}"
if [[ " ${P[*]} " == *"compose.prod.yaml"* && " ${P[*]} " != *"compose.staging.yaml"* ]]; then
  echo "Refusing: this looks like production. Chaos drills run on local or staging only." >&2
  exit 2
fi
trap '"${P[@]}" start "$svc" >/dev/null' EXIT   # never leave the node down
echo "$(date +%T) stopping $svc for $seconds s"
"${P[@]}" stop "$svc"
sleep "$seconds"
echo "$(date +%T) starting $svc again"
"${P[@]}" start "$svc"
trap - EXIT
echo "Watch the dashboard's Network health page: the incident heals by itself."
