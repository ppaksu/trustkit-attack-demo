#!/usr/bin/env bash
# Approved normal operation: two operator approvals -> timelock -> execution.
set -euo pipefail
umask 077
DEMO_ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
export GUARDIAN_KIT_DIR=${GUARDIAN_KIT_DIR:-"$DEMO_ROOT/../guardian-kit"}
exec python3 "$DEMO_ROOT/demo-defi-devnet.py" normal
