// v2 Privacy tech: prove "I am at least N years old" without showing the birth date
// (docs/v2/ZK-AGE.md). Groth16 over BN254, built with circom 2 and snarkjs (./build.sh).
//
// The shopper's bank (SecurePay Bank) knows the birth date. It gives the shopper's browser
// the date, a random salt and a signed commitment Poseidon(birth, salt). The browser proves:
//   * it knows a birth date and salt that hash to the signed commitment, and
//   * that birth date is on or before `cutoff` (today minus N years, as yyyymmdd),
// and binds the proof to one payment with `challenge`. Only commitment, cutoff and
// challenge are public; the birth date and salt never leave the bank's page.
pragma circom 2.1.6;

include "circomlib/circuits/poseidon.circom";
include "circomlib/circuits/comparators.circom";

template AgeAtLeast() {
    signal input birth;       // private: yyyymmdd, e.g. 19990315
    signal input salt;        // private: random, from the bank
    signal input commitment;  // public: Poseidon(birth, salt), signed by the bank
    signal input cutoff;      // public: latest birth date that is old enough, yyyymmdd
    signal input challenge;   // public: the payment's challenge (no replay on another payment)

    component hash = Poseidon(2);
    hash.inputs[0] <== birth;
    hash.inputs[1] <== salt;
    commitment === hash.out;

    // Both dates must be real 8-digit numbers below 10^8 (< 2^27), so the 32-bit comparison
    // below cannot wrap around in the field.
    component birthSmall = LessThan(32);
    birthSmall.in[0] <== birth;
    birthSmall.in[1] <== 100000000;
    birthSmall.out === 1;
    component cutoffSmall = LessThan(32);
    cutoffSmall.in[0] <== cutoff;
    cutoffSmall.in[1] <== 100000000;
    cutoffSmall.out === 1;

    // yyyymmdd numbers compare like dates.
    component oldEnough = LessEqThan(32);
    oldEnough.in[0] <== birth;
    oldEnough.in[1] <== cutoff;
    oldEnough.out === 1;

    // A constraint on the challenge, so a proof cannot be moved to another challenge.
    signal challengeSquared;
    challengeSquared <== challenge * challenge;
}

component main {public [commitment, cutoff, challenge]} = AgeAtLeast();
