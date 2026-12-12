// Helpers for build.sh (docs/v2/ZK-AGE.md).
//   node tools.mjs constants          Poseidon constants for t = 3 (two inputs), as JSON
//   node tools.mjs vector WASM ZKEY   a known-good proof and its inputs, for the gateway tests
import { readFileSync } from "node:fs";
import * as snarkjs from "snarkjs";
import { buildPoseidon } from "circomlibjs";

const [cmd, wasm, zkey] = process.argv.slice(2);

if (cmd === "constants") {
  const path = new URL("./node_modules/circomlibjs/src/poseidon_constants.json", import.meta.url);
  const { C, M } = JSON.parse(readFileSync(path, "utf8"));
  // Index 1 is t = 3. Rounds: 8 full, 57 partial (circomlibjs N_ROUNDS_P[1]).
  console.log(JSON.stringify({ t: 3, rounds_f: 8, rounds_p: 57, C: C[1], M: M[1] }));
} else if (cmd === "vector") {
  const poseidon = await buildPoseidon();
  const birth = 19990315;
  const salt = 271828182845904523536028747135266249775724709369995957496696762772407663035n;
  const commitment = poseidon.F.toString(poseidon([birth, salt]));
  const input = { birth, salt: salt.toString(), commitment, cutoff: 20081212, challenge: "12345678901234567890" };
  const { proof, publicSignals } = await snarkjs.groth16.fullProve(input, wasm, zkey);
  console.log(JSON.stringify({ input: { birth, salt: input.salt }, commitment, proof, publicSignals }, null, 1));
  process.exit(0);
} else {
  console.error("usage: node tools.mjs constants | vector WASM ZKEY");
  process.exit(2);
}
