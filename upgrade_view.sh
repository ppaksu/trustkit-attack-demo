#!/usr/bin/env bash
# Read-only view of the controlled Devnet program's upgrade authority and code.
set -euo pipefail
DEMO_ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
export GUARDIAN_KIT_DIR=${GUARDIAN_KIT_DIR:-"$DEMO_ROOT/../guardian-kit"}
exec python3 "$DEMO_ROOT/demo-upgrade-devnet.py" view
