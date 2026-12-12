"""Check a Groth16 proof (snarkjs format) over BN254, in Python (docs/v2/ZK-AGE.md).

The proof and public signals come from a shopper's browser, so everything is checked before
any curve arithmetic: each number is a decimal string below the field size, each point is
on its curve (G2 points also in the right subgroup), and the number of public signals
matches the verification key. Then the pairing equation

    e(A, B) = e(alpha, beta) * e(L, gamma) * e(C, delta),  L = IC0 + sum(s_i * IC_i)

is checked as one product of four Miller loops and a single final exponentiation (about
half a second in pure Python; py_ecc's optimized BN254 code).
"""
import json
import re
from functools import cache
from pathlib import Path

from py_ecc.optimized_bn128 import (
    FQ,
    FQ2,
    FQ12,
    add,
    b,
    b2,
    curve_order,
    field_modulus,
    final_exponentiate,
    is_inf,
    is_on_curve,
    multiply,
    neg,
    normalize,
    pairing,
)

NUMBER = re.compile(r"^[0-9]{1,78}$")
KEY_FILE = Path(__file__).with_name("verification_key.json")


class BadProof(ValueError):
    pass


def _int(value, below: int) -> int:
    if not isinstance(value, str) or not NUMBER.match(value):
        raise BadProof("not a number")
    n = int(value)
    if n >= below:
        raise BadProof("out of range")
    return n


def _g1(p) -> tuple:
    if not (isinstance(p, list) and len(p) == 3 and p[2] == "1"):
        raise BadProof("bad G1 point")
    point = (FQ(_int(p[0], field_modulus)), FQ(_int(p[1], field_modulus)), FQ(1))
    if is_inf(point) or not is_on_curve(point, b):
        raise BadProof("G1 point not on the curve")
    return point


def _fq2(pair) -> FQ2:
    if not (isinstance(pair, list) and len(pair) == 2):
        raise BadProof("bad FQ2")
    return FQ2([_int(pair[0], field_modulus), _int(pair[1], field_modulus)])


def _g2(p) -> tuple:
    if not (isinstance(p, list) and len(p) == 3 and p[2] == ["1", "0"]):
        raise BadProof("bad G2 point")
    point = (_fq2(p[0]), _fq2(p[1]), FQ2.one())
    if is_inf(point) or not is_on_curve(point, b2):
        raise BadProof("G2 point not on the curve")
    if not is_inf(multiply(point, curve_order)):  # G2 has a cofactor: check the subgroup
        raise BadProof("G2 point not in the subgroup")
    return point


@cache
def _key():
    vk = json.loads(KEY_FILE.read_text())
    if vk.get("protocol") != "groth16" or vk.get("curve") != "bn128":
        raise RuntimeError("unexpected verification key")
    return {"alpha": _g1(vk["vk_alpha_1"]), "beta": _g2(vk["vk_beta_2"]),
            "gamma": _g2(vk["vk_gamma_2"]), "delta": _g2(vk["vk_delta_2"]),
            "ic": [_g1(p) for p in vk["IC"]], "n_public": vk["nPublic"]}


def verify(proof: dict, public_signals: list) -> bool:
    """True only for a valid proof of these public signals. BadProof for malformed input."""
    if not isinstance(proof, dict) or not isinstance(public_signals, list):
        raise BadProof("bad shape")
    if proof.get("protocol", "groth16") != "groth16" or proof.get("curve", "bn128") != "bn128":
        raise BadProof("not a Groth16 BN254 proof")
    key = _key()
    if len(public_signals) != key["n_public"]:
        raise BadProof("wrong number of public signals")
    signals = [_int(s, curve_order) for s in public_signals]
    a, bb, c = _g1(proof.get("pi_a")), _g2(proof.get("pi_b")), _g1(proof.get("pi_c"))

    acc = key["ic"][0]
    for s, point in zip(signals, key["ic"][1:], strict=True):
        acc = add(acc, multiply(point, s))
    if is_inf(acc):
        raise BadProof("degenerate public input")
    acc = normalize(acc)
    acc = (acc[0], acc[1], FQ(1))

    product = (pairing(bb, neg(a), final_exponentiate=False)
               * pairing(key["beta"], key["alpha"], final_exponentiate=False)
               * pairing(key["gamma"], acc, final_exponentiate=False)
               * pairing(key["delta"], c, final_exponentiate=False))
    return final_exponentiate(product) == FQ12.one()
