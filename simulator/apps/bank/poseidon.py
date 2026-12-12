"""Poseidon hash over the BN254 scalar field, two inputs (t = 3), as circomlib's.

The bank commits to a shopper's birth date with it (docs/v2/ZK-AGE.md); the browser proves
facts about the committed date with the circom circuit, which uses circomlib's Poseidon. The
round constants and matrix come from circomlibjs (poseidon_t3.json, written by zk/build.sh),
and tests check this against a hash computed by circomlibjs itself.
"""
import json
from functools import cache
from pathlib import Path

# The BN254 scalar field order r (snarkjs/circom's default prime).
FIELD = 21888242871839275222246405745257275088548364400416034343698204186575808495617


@cache
def _params():
    data = json.loads((Path(__file__).with_name("poseidon_t3.json")).read_text())
    C = [int(c, 16) if str(c).startswith("0x") else int(c) for c in data["C"]]
    M = [[int(m, 16) if str(m).startswith("0x") else int(m) for m in row] for row in data["M"]]
    return data["t"], data["rounds_f"], data["rounds_p"], C, M


def poseidon2(a: int, b: int) -> int:
    t, rounds_f, rounds_p, C, M = _params()
    state = [0, a % FIELD, b % FIELD]
    for r in range(rounds_f + rounds_p):
        state = [(s + C[r * t + i]) % FIELD for i, s in enumerate(state)]
        if r < rounds_f // 2 or r >= rounds_f // 2 + rounds_p:
            state = [pow(s, 5, FIELD) for s in state]
        else:
            state[0] = pow(state[0], 5, FIELD)
        state = [sum(M[i][j] * state[j] for j in range(t)) % FIELD for i in range(t)]
    return state[0]
