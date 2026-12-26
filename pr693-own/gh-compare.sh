#!/bin/sh
# Start from the repository's root. compare.py, own_calc.py, own_calc_2.py, facts.json and facts_2.json lie beside this file.
here=$(cd "$(dirname "$0")" && pwd)
python "$here/compare.py"
code=$?
echo "exit code: $code"
exit "$code"
