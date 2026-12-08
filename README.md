# TRUSTKIT Devnet demo

This repository contains the demo entry points and runner for Guardian Kit. The attack scenario simulates an **unapproved withdrawal-cap change** against our own Solana Devnet DeFi example program. It does not attack a third-party protocol or move user funds.

The demo reads the current withdrawal cap, proposes `u64::MAX` using the example program's operator key, waits for Guardian Kit to cancel the proposal, sends the initial Discord alert and optional LLM follow-up, then checks that the on-chain cap and account hash did not change.

## Files

- `view.sh`: read-only view of the current on-chain withdrawal cap and account hash
- `withdraw_cap_attack.sh`: unapproved maximum withdrawal-cap change, guardian cancellation, Discord alerts, and unchanged-state check
- `admin.sh`: two-operator approved change, timelock wait, and successful execution
- `fee_view.sh`: read-only view of the controlled Token-2022 mint's current and upcoming transfer fee
- `fee_attack.sh`: unapproved 90% transfer-fee change, guardian cancellation, Discord alerts, and unchanged-mint check
- `fee_admin.sh`: approved low transfer-fee change after the timelock
- `demo-defi-devnet.py`, `demo-fee-devnet.py`, `fee_chain.py`: scenario runners and read-only Devnet helpers

Attack entry points use the `<scenario>_attack.sh` naming pattern. The withdrawal-cap and fee scenarios use different controlled Devnet programs and fixtures; do not present them as the same attack.

## Run with your own test fixture

The scripts require a built [Guardian Kit](https://github.com/ppaksu/guardian-kit) checkout and Devnet deployments under your control. The withdrawal-cap scenario needs a **private** fixture containing `.gf-config.json`, `policy.json`, and operator keypairs `r1.json`–`r3.json`. The fee scenario needs its own `policy.json`, `fee_admin.json`, and `guardian.json`. Fixtures and credentials are intentionally not published here. To reproduce the demo, deploy and onboard your own example programs first; do not point this at a third-party program.

The wrappers default to sibling local checkouts (`guardian-kit`, `guardian-kit-demo`, and `guardian-feed`). Set `GUARDIAN_KIT_DIR`, `GUARDIAN_DEFI_FIXTURE_DIR`, or `GUARDIAN_DEMO_FIXTURE_DIR` if your paths differ. The commands are:

```bash
./view.sh
./withdraw_cap_attack.sh
./view.sh
./admin.sh
./view.sh

./fee_view.sh
./fee_attack.sh
./fee_view.sh
./fee_admin.sh
./fee_view.sh
```

The attack scripts read `GUARDIAN_DEMO_ENV_FILE` (default: sibling `guardian-feed/.env`) for `GUARDIAN_DISCORD_WEBHOOK_URL` and `LLM_API_KEY` (or `OPENROUTER_API_KEY`). View and admin scripts do not need that file. Never commit the file or fixtures. Successful attack runs print the before/after setting and cancelled proposal ID, save a private `report.json`, and check that both Discord notifications were delivered. Normal operations wait for their on-chain timelocks, so they can take several minutes.

The presentation's Devnet example used guard `MbGawDg95S17iri2UF97DgvqEJA4bFYvuWRjKMxZPZK` and state account `E57n8bNc6fRfBPrCeAPK5XRpMLVZ924AdApB3a9b4Z1Z`. These are public addresses, not reusable credentials.
