# TRUSTKIT Devnet demo

This repository contains the demo entry points and runner for Guardian Kit. The attack scenario simulates an **unapproved withdrawal-cap change** against our own Solana Devnet DeFi example program. It does not attack a third-party protocol or move user funds.

The demo reads the current withdrawal cap, proposes `u64::MAX` using the example program's operator key, waits for Guardian Kit to cancel the proposal, sends the initial Discord alert and optional LLM follow-up, then checks that the on-chain cap and account hash did not change.

## Files

- `view.sh`: read-only view of the current on-chain withdrawal cap and account hash
- `withdraw_cap_attack.sh`: unapproved maximum withdrawal-cap change, guardian cancellation, Discord alerts, and unchanged-state check
- `admin.sh`: two-operator approved change, timelock wait, and successful execution
- `demo-defi-devnet.py`: shared Devnet transaction, monitoring, alert, and before/after checks

Attack entry points use the `<scenario>_attack.sh` naming pattern. A `fee_attack.sh` will be added only when its own end-to-end demo is ready; the existing withdrawal-cap scenario must not be presented as a fee attack.

## Run with your own test fixture

The scripts require a built [Guardian Kit](https://github.com/ppaksu/guardian-kit) checkout, a Devnet example deployment under your control, and a **private** fixture containing `.gf-config.json`, `policy.json`, and operator keypairs `r1.json`–`r3.json`. The fixture and credentials are intentionally not published here. To reproduce the demo, deploy and onboard your own example program first; do not point this at a third-party program.

Set `GUARDIAN_KIT_DIR` and `GUARDIAN_DEFI_FIXTURE_DIR` to their local paths, then run:

```bash
./view.sh
./withdraw_cap_attack.sh
./view.sh
./admin.sh
./view.sh
```

For `withdraw_cap_attack.sh`, set `GUARDIAN_DEMO_ENV_FILE` to a private environment file providing `GUARDIAN_DISCORD_WEBHOOK_URL` and `LLM_API_KEY` (or `OPENROUTER_API_KEY`). `view.sh` and `admin.sh` do not need that file. Never commit the file or fixture. A successful attack run prints the pre/post cap, the cancelled proposal ID, and a private `report.json` path. It also checks that both Discord notifications were delivered.

The presentation's Devnet example used guard `MbGawDg95S17iri2UF97DgvqEJA4bFYvuWRjKMxZPZK` and state account `E57n8bNc6fRfBPrCeAPK5XRpMLVZ924AdApB3a9b4Z1Z`. These are public addresses, not reusable credentials.
