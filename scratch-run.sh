export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
timeout 1080 python -m pytest -q --tb=no -rsx -p no:cacheprovider tests/income_resources tests/mortality_ses tests/test_axiom_benefit_bridge.py tests/open_population > ../s.txt 2>&1
grep -E "^(SKIPPED|XFAIL)" ../s.txt | sed -E 's/^SKIPPED \[([0-9]+)\] [^:]+:[0-9]+: /\1 /' | cut -c1-170 | awk '{n=$1; $1=""; if (n ~ /^[0-9]+$/) t[$0]+=n; else print n $0} END {for (k in t) print t[k] k}' | sort -rn | head -40
tail -1 ../s.txt
