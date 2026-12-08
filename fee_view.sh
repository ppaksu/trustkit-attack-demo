#!/usr/bin/env bash
# Read-only Token-2022 fee state on the controlled Devnet mint.
set -euo pipefail
DEMO_ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
export GUARDIAN_KIT_DIR=${GUARDIAN_KIT_DIR:-"$DEMO_ROOT/../guardian-kit"}
exec python3 "$DEMO_ROOT/demo-fee-devnet.py" view
