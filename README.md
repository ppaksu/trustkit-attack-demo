# TRUSTKIT Devnet demo

This repository contains the demo entry points and runner for Guardian Kit. The **main scenario** simulates an unapproved program upgrade against our own Solana Devnet DeFi example program. Secondary scenarios change a withdrawal cap or Token-2022 transfer fee. None attacks a third-party protocol or moves user funds.

The upgrade demo reads the program's code hash and last deployment slot, proposes a code buffer using the example program's operator key, waits for Guardian Kit to cancel it, retries execution to show the guard program's rejection in RPC simulation, and checks that the code hash and deploy slot did not change. It then sends the initial Discord alert and optional LLM follow-up. The candidate is an unapproved test binary; the demo does not claim that it contains a real exploit.

## Files

- `upgrade_view.sh`: read-only view of the controlled program's upgrade authority, deploy slot, and code hash
- `upgrade_attack.sh`: unapproved upgrade, guardian cancellation, rejected execute simulation, Discord alerts, and unchanged-code check
- `view.sh`: read-only view of the current on-chain withdrawal cap and account hash
- `withdraw_cap_attack.sh`: unapproved maximum withdrawal-cap change, guardian cancellation, Discord alerts, and unchanged-state check
- `admin.sh`: two-operator approved change, timelock wait, and successful execution
- `fee_view.sh`: read-only view of the controlled Token-2022 mint's current and upcoming transfer fee
- `fee_attack.sh`: unapproved 90% transfer-fee change, guardian cancellation, Discord alerts, and unchanged-mint check
- `demo-upgrade-devnet.py`, `demo-defi-devnet.py`, `demo-fee-devnet.py`, `fee_chain.py`: scenario runners and read-only Devnet helpers

Attack entry points use the `<scenario>_attack.sh` naming pattern. Upgrade and withdrawal-cap scenarios use the same controlled example program, but guard different authorities. The fee scenario uses a separate controlled Token-2022 mint.

## Run with your own test fixture

The scripts require a built [Guardian Kit](https://github.com/ppaksu/guardian-kit) checkout and Devnet deployments under your control. The upgrade scenario needs a **private** fixture containing `.gf.json`, `policy.json`, and proposer/guardian keypairs. The withdrawal-cap scenario additionally needs `.gf-config.json` and operator keypairs `r1.json`–`r3.json`. The fee scenario needs its own `policy.json`, `fee_admin.json`, and `guardian.json`. Fixtures and credentials are intentionally not published here. To reproduce the demo, deploy and onboard your own example programs first; do not point this at a third-party program.

The wrappers default to sibling local checkouts (`guardian-kit`, `guardian-kit-demo`, and `guardian-feed`). Set `GUARDIAN_KIT_DIR`, `GUARDIAN_DEFI_FIXTURE_DIR`, or `GUARDIAN_DEMO_FIXTURE_DIR` if your paths differ. The commands are:

```bash
./upgrade_view.sh
./upgrade_attack.sh
./upgrade_view.sh

./view.sh
./withdraw_cap_attack.sh
./view.sh
./admin.sh
./view.sh

./fee_view.sh
./fee_attack.sh
./fee_view.sh
./fee_view.sh
```

The attack scripts read `GUARDIAN_DEMO_ENV_FILE` (default: sibling `guardian-feed/.env`) for `GUARDIAN_DISCORD_WEBHOOK_URL` and `LLM_API_KEY` (or `OPENROUTER_API_KEY`). View and admin scripts do not need that file. Never commit the file or fixtures. Successful attack runs print the before/after setting and cancelled proposal ID and save a private `report.json`. All three attack runners wait for a confirmed initial Discord alert, retrying transient delivery failures through the case outbox. The optional LLM follow-up is reported separately: a free-model or second-message failure does not turn a confirmed on-chain defense into a failed demo. Normal operations wait for their on-chain timelocks, so they can take several minutes.

The presentation's Devnet example used guard `MbGawDg95S17iri2UF97DgvqEJA4bFYvuWRjKMxZPZK` and state account `E57n8bNc6fRfBPrCeAPK5XRpMLVZ924AdApB3a9b4Z1Z`. These are public addresses, not reusable credentials.
