# TRUSTKIT Devnet attack demo

This repository contains the attack-demo entry point and its runner for Guardian Kit. It simulates an **unapproved admin change** against our own Solana Devnet DeFi example program. It does not attack a third-party protocol or move user funds.

The demo reads the current withdrawal cap, proposes `u64::MAX` using the example program's operator key, waits for Guardian Kit to cancel the proposal, sends the initial Discord alert and optional LLM follow-up, then checks that the on-chain cap and account hash did not change.

## Files

- `attack-defi-devnet.sh`: terminal entry point shown in the presentation
- `demo-defi-devnet.py`: Devnet transaction, monitoring, alert, and before/after checks

## Run with your own test fixture

The scripts require a built [Guardian Kit](https://github.com/ppaksu/guardian-kit) checkout, a Devnet example deployment under your control, and a **private** fixture containing `.gf-config.json`, `policy.json`, and operator keypairs `r1.json`–`r3.json`. The fixture and credentials are intentionally not published here. To reproduce the demo, deploy and onboard your own example program first; do not point this at a third-party program.

Set `GUARDIAN_KIT_DIR`, `GUARDIAN_DEFI_FIXTURE_DIR`, and `GUARDIAN_DEMO_ENV_FILE` to their local paths, then run:

```bash
./attack-defi-devnet.sh
```

The private environment file must provide `GUARDIAN_DISCORD_WEBHOOK_URL` and `LLM_API_KEY` (or `OPENROUTER_API_KEY`). Never commit that file or the fixture. A successful run prints the pre/post cap, the cancelled proposal ID, and a private `report.json` path. It also checks that both Discord notifications were delivered.

The presentation's Devnet example used guard `MbGawDg95S17iri2UF97DgvqEJA4bFYvuWRjKMxZPZK` and state account `E57n8bNc6fRfBPrCeAPK5XRpMLVZ924AdApB3a9b4Z1Z`. These are public addresses, not reusable credentials.
