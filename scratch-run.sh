#!/usr/bin/env bash
# Checks for pull request 693. Run it from the repository's root, with bash.
# Its helpers lie in pr693-checks/. One line per result, with the exit code.
set -uo pipefail
export PYTHONPATH="src${PYTHONPATH:+:$PYTHONPATH}"
CHECKS=pr693-checks
STEM=psid_yearly_labor_income
MODULES=(
  "src/populace_dynamics/data/$STEM.py"
  "src/populace_dynamics/data/${STEM}_registry.py"
)
TESTS=(
  "tests/income_resources/test_$STEM.py"
  "tests/income_resources/test_${STEM}_table.py"
  "tests/income_resources/test_${STEM}_properties.py"
  "tests/income_resources/test_${STEM}_metadata.py"
)
failed=0
report() {
  echo "RESULT $1: exit $2"
  if [ "$2" -ne 0 ]; then failed=1; fi
}

ruff check "${MODULES[@]}" "${TESTS[@]}"
report "ruff check" $?
black --check "${MODULES[@]}" "${TESTS[@]}"
report "black --check" $?
python "$CHECKS/gh-syntax.py"
report "the modules' code is that of 30b18158" $?
for file in "${TESTS[@]}"; do
  python -m pytest -q -p no:cacheprovider --tb=short "$file"
  report "$file" $?
done
echo "RESULT all: exit $failed"
exit "$failed"
