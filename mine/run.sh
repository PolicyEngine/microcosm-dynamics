set -u
ls tests/open_population | head -20
for f in immigration_gate_cells immigrant_families entry_ages; do
  start=$(date +%s)
  python -m pytest -q -p no:cacheprovider --durations=14 tests/open_population/test_$f.py 2>&1 | tail -20
  echo "$f took $(( $(date +%s) - start )) s"
done
python mine/probe.py
