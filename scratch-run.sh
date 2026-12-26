#!/usr/bin/env bash
# Planted faults for pull request 693. Run it from the repository's root,
# with bash. Its helper lies in pr693-checks/. The unchanged tests run first
# and have to pass. Then each fault is planted, tested and undone.
set -uo pipefail
python pr693-checks/gh-faults.py
code=$?
echo "RESULT planted faults: exit $code"
exit "$code"
