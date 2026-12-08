#!/usr/bin/env bash
# Read-only view of the controlled Devnet example's current operating state.
set -euo pipefail
DEMO_ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
export GUARDIAN_KIT_DIR=${GUARDIAN_KIT_DIR:-"$DEMO_ROOT/../guardian-kit"}
exec python3 "$DEMO_ROOT/demo-defi-devnet.py" view
