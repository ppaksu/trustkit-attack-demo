#!/usr/bin/env bash
# Token-2022 fee attack demo on the project's own Devnet mint.
set -euo pipefail
umask 077
DEMO_ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
export GUARDIAN_KIT_DIR=${GUARDIAN_KIT_DIR:-"$DEMO_ROOT/../guardian-kit"}
ENV_FILE=${GUARDIAN_DEMO_ENV_FILE:-"$DEMO_ROOT/../guardian-feed/.env"}
if [ ! -f "$ENV_FILE" ]; then
  echo "Private .env not found. Set GUARDIAN_DEMO_ENV_FILE to its path." >&2
  exit 2
fi
set -a
# shellcheck disable=SC1090
source "$ENV_FILE"
set +a
exec python3 "$DEMO_ROOT/demo-fee-devnet.py" attack
