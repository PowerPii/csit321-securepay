# Privacy tech, future direction: confidential computing (v2, Could, design note)

This is a design note, not code. It explains how SecurePay's two most sensitive parts, the
**card vault** and **fraud scoring**, could run inside hardware-protected "enclaves", so that
even whoever runs the server cannot read card numbers or shoppers' data while they are being
used. It sits with the other privacy tech: [ZK-AGE.md](ZK-AGE.md) (prove "18 or over" without
a birth date) and [PASSKEYS.md](PASSKEYS.md) (sign in without a shared secret).

## The gap it closes

Data has three states. We already protect two of them:

| State | Today | Where |
| --- | --- | --- |
| **In transit** | TLS 1.2+ everywhere, HMAC-signed API replies and webhooks | Caddy, `apps/events/signing.py` |
| **At rest** | Card data AES-256-GCM in a separate vault database, deleted after use; signing secrets Fernet-encrypted; keyed hashes instead of emails and IPs | `apps/vault/service.py`, `apps/security/keyring.py`, `apps/risk/hashing.py` |
| **In use** | **Not protected.** To send a card to the network, the gateway decrypts it in ordinary process memory. Anyone with root on the VM, a memory dump, or access to the hypervisor could read it | the gateway process |

The decryption keys live in environment variables on the same VM. So, honestly, our trust
boundary is "the VM and whoever administers it" (the operator, and the cloud provider). The
URS asks no more than this, and for a student project it is reasonable; for a real processor
it is the weakest point. **Confidential computing protects data in use**: the CPU encrypts the
enclave's memory with keys the operator never sees, and can prove to a remote party exactly
what code is running (remote attestation).

## The hardware options

| Technology | Isolates | What it is like to use | Fit for us |
| --- | --- | --- | --- |
| **Intel SGX** | One part of a process (an enclave) | The smallest trusted code, but the code must be split into trusted and untrusted halves (or run with a library OS such as Gramine). Enclave memory is limited and system calls leave the enclave. Removed from recent consumer CPUs; still on Xeon servers | Strong for a tiny vault service; heavy engineering for Django |
| **AMD SEV-SNP** | A whole VM (Confidential VM) | Run an unchanged Linux VM; memory encrypted per VM with integrity protection; attestation report from the AMD secure processor | Easiest: our Docker stack could run unchanged |
| **Intel TDX** | A whole VM (trust domain) | Same model as SEV-SNP, on Intel | Same as SEV-SNP |
| **AWS Nitro Enclaves** | A separate small VM carved from an EC2 instance | No network, no disk, no interactive access; talks to its parent only over a local vsock. Attestation document signed by AWS; AWS KMS can release keys only to an enclave with the expected image hash | Very close to what a card vault needs, but on AWS, and we host on Google Cloud |

On Google Cloud, where we host, **Confidential VMs** (AMD SEV/SEV-SNP, Intel TDX) run only on
certain machine series (such as N2D, C2D, C3D and C3), not on the `e2-medium` we use today
([supported configurations](https://docs.cloud.google.com/confidential-computing/confidential-vm/docs/supported-configurations)).
So adopting any of this means a machine change and more cost; that is the main reason it is a
design note for v2 and not a build.

## Proposed design

Split out the two parts that handle secrets, and leave everything else as it is:

```
 shopper ──TLS──> Caddy ──> gateway (Django, ordinary VM: orders, ledger, dashboard)
                                │  card fields go straight to the vault, never through Django
                                ▼
                 ┌──────────── enclave (attested) ─────────────┐
                 │ vault service:  TLS ends here for /card      │
                 │   encrypt with a key released by KMS only    │──> network (ISO 8583, TLS)
                 │   to this image hash; decrypt only to send   │
                 │ scoring service: features → HGB model → score│
                 └──────────────────────────────────────────────┘
                                ▲ attestation report checked by KMS (and by anyone: published hash)
```

1. **Vault in an enclave.** A small vault service (today's `apps/vault/service.py` logic,
   outside Django) runs in the enclave. The checkout's card form posts the card to the vault
   directly (TLS terminates inside the enclave), and the gateway only ever gets back the token
   and the card summary it already gets today. The vault decrypts a card only to send it to the
   network, inside the enclave.
2. **Keys released only on attestation.** The vault key is not in an environment variable any
   more. A key management service (Google Cloud KMS with Confidential Space, or AWS KMS with
   Nitro) releases it only to an enclave whose measured image matches the hash we built and
   published. A changed or debug image gets no key. An operator with root sees encrypted memory.
3. **Fraud scoring in the enclave too.** Screening's inputs are already hashed keys and counts,
   but the model's features describe a shopper's behaviour, and the model itself is something a
   processor guards. Running `features → model → policy` in the enclave keeps both from the
   operator. The decision record leaves the enclave as today (score, reasons, explanation), so
   analysts and the audit trail lose nothing.
4. **Remote attestation for merchants.** A future `GET /v1/attestation` could return the latest
   attestation report and image hash, so a merchant (or an assessor) can check for themselves
   which code handles cards, instead of trusting us.

## What stays the same, and what it costs

- The API, the dashboard, the ledger and the event flow do not change. Only the vault and
  screening move, behind interfaces they already have (`tokenise/take/peek`, `Pipeline.screen`).
- **Latency.** VM-level enclaves (SEV-SNP, TDX) add a few per cent; screening's 200 ms target
  (NFR-PER-02) has room. SGX would cost more per call because each exit from the enclave is slow.
- **Operations.** Debugging inside an enclave is deliberately hard (no shell into Nitro, no
  memory dumps). Logs must be designed to leave the enclave without card data, which our log
  masking (`apps/common/logmask.py`) already does.
- **Money.** A confidential machine series costs more than `e2-medium`, and the vault would
  want its own machine. Not justified for the course; justified for a real processor.

## What it does not solve

- A bug in the code inside the enclave can still leak data; attestation proves *which* code
  runs, not that it is correct. The enclave's code should be small and reviewed.
- Side-channel attacks on enclaves are an active research area; vendors patch them through
  microcode and firmware, which attestation reports by version.
- It does not replace PCI DSS controls (access, logging, network segmentation); it narrows who
  can see card data while it is being used.

## If we built it (rough plan, after M6)

1. Move the vault to its own small service with the same interface, still on a normal VM.
2. Run that service on a Confidential VM (SEV-SNP) and verify the attestation report in CI.
3. Move the vault key to Cloud KMS with an attestation-bound release policy; delete the
   environment variable.
4. Move scoring next to it; then add `GET /v1/attestation`.
