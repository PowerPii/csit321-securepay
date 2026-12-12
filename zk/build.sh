#!/usr/bin/env bash
# Builds the over-18 circuit and runs a fresh Groth16 trusted setup (docs/v2/ZK-AGE.md).
#
#   cd zk && npm ci && ./build.sh
#
# Writes:
#   frontend/bank/public/zk/age.wasm, age.zkey  - what the bank's page needs to prove
#   gateway/apps/agecheck/verification_key.json - what the gateway needs to check
#   gateway/apps/agecheck/test_vector.json      - a known-good proof for the gateway's tests
#   simulator/apps/bank/poseidon_t3.json        - Poseidon constants, so the bank can commit
#
# The setup is a two-step ceremony run by us (a fresh phase-1 "powers of tau" and one
# phase-2 contribution), each with 64 random bytes that are thrown away. That is enough for
# a sandbox, not for real money: a real deployment would use a public phase-1 ceremony and
# several independent phase-2 contributors. Running this again makes new keys: the bank's
# files and the gateway's verification key must then be deployed together.
set -euo pipefail
cd "$(dirname "$0")"
root="$(cd .. && pwd)"
S="npx --no-install snarkjs"
out=build
rm -rf "$out" && mkdir -p "$out"
entropy() { head -c 64 /dev/urandom | base64 | tr -d '\n'; }

npx --no-install circom2 over18.circom --r1cs --wasm -l node_modules -o "$out"
$S r1cs info "$out/over18.r1cs"

$S powersoftau new bn128 11 "$out/pot_0.ptau"
$S powersoftau contribute "$out/pot_0.ptau" "$out/pot_1.ptau" --name="SecurePay phase 1" -e="$(entropy)"
$S powersoftau prepare phase2 "$out/pot_1.ptau" "$out/pot.ptau"
$S groth16 setup "$out/over18.r1cs" "$out/pot.ptau" "$out/age_0.zkey"
$S zkey contribute "$out/age_0.zkey" "$out/age.zkey" --name="SecurePay phase 2" -e="$(entropy)"
$S zkey verify "$out/over18.r1cs" "$out/pot.ptau" "$out/age.zkey"
$S zkey export verificationkey "$out/age.zkey" "$out/verification_key.json"

mkdir -p "$root/frontend/bank/public/zk" "$root/gateway/apps/agecheck"
cp "$out/over18_js/over18.wasm" "$root/frontend/bank/public/zk/age.wasm"
cp "$out/age.zkey" "$root/frontend/bank/public/zk/age.zkey"
cp "$out/verification_key.json" "$root/gateway/apps/agecheck/verification_key.json"
node tools.mjs constants > "$root/simulator/apps/bank/poseidon_t3.json"
node tools.mjs vector "$out/over18_js/over18.wasm" "$out/age.zkey" \
  > "$root/gateway/apps/agecheck/test_vector.json"
( cd "$root" && sha256sum frontend/bank/public/zk/age.wasm frontend/bank/public/zk/age.zkey \
    gateway/apps/agecheck/verification_key.json ) > SHA256SUMS
echo "Done. Keys and files written; see SHA256SUMS."
