/// <reference types="vitest/config" />
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// SecurePay Bank's online banking (v2 bank sandbox, docs/v2/BANK.md). Served at
// https://bank.<domain>/ by Caddy, which forwards /api/* to the bank (the simulator's issuer
// node) as /bank/api/*.
export default defineConfig({
  base: "/",
  plugins: [react()],
  build: { sourcemap: false },
  // `npm run dev` (or `npm run preview` after a build) with the simulator on :8001.
  server: { proxy: { "/api": { target: "http://localhost:8001", rewrite: (p) => `/bank${p}` } } },
  preview: { proxy: { "/api": { target: "http://localhost:8001", rewrite: (p) => `/bank${p}` } } },
  test: { environment: "jsdom" },
});
