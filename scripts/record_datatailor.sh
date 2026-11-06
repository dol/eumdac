#!/usr/bin/env bash
# Re-record the datatailor replay fixtures against the live OPE APIs.
#
# Usage:  ./scripts/record_datatailor.sh
#
# Prompts for the v2 credentials (input is hidden), verifies them with
# 'eumdac auth', then runs the datatailor tests in INTEGRATION_TESTING mode
# which overwrites tests/data/test_datatailor.TestDataTailor.pickle.gz.
set -euo pipefail
cd "$(dirname "$0")/.."

read -rsp "EUMDAC_USER: " EUMDAC_USER; echo
read -rsp "EUMDAC_PW:   " EUMDAC_PW;   echo
export EUMDAC_USER EUMDAC_PW

echo "==> Verifying credentials (eumdac auth)..."
uv run -p3.14 eumdac auth

echo "==> Recording datatailor fixtures (INTEGRATION_TESTING=on)..."
INTEGRATION_TESTING=on uv run -p3.14 pytest tests/test_datatailor.py -v

echo "==> Done. Updated fixture:"
git status --short tests/data/
