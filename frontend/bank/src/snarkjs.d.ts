// snarkjs ships no types; only what ProveAge.tsx uses (v2 ZK age proofs).
declare module "snarkjs" {
  export const groth16: {
    fullProve(
      input: Record<string, string | number>,
      wasm: string,
      zkey: string,
      logger?: unknown,
      wtnsCalcOptions?: unknown,
      proverOptions?: { singleThread?: boolean },
    ): Promise<{ proof: Record<string, unknown>; publicSignals: string[] }>;
  };
}
