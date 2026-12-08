#!/usr/bin/env bash
# Approved fee change on the project's own Devnet mint.
set -euo pipefail
umask 077
DEMO_ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
export GUARDIAN_KIT_DIR=${GUARDIAN_KIT_DIR:-"$DEMO_ROOT/../guardian-kit"}
exec python3 "$DEMO_ROOT/demo-fee-devnet.py" normal
