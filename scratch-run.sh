export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
F="$(ls tests/cohorts/test_psid2010*.py tests/estimates/test_career.py tests/estimates/test_lifetime_measure*.py tests/ss/test_*.py tests/cola_track_a/test_*.py tests/track_a_v2/test_*.py)"
mkdir -p mine/logs
echo "files: $(echo "$F" | wc -l)"
echo "$F" | timeout 1080 xargs -P 4 -I{} sh -c 'n=$(echo {} | tr / - | sed s/.py//); python -m pytest -q -rf --tb=line -p no:cacheprovider --basetemp=mine/tmp-$n {} > mine/logs/$n.txt 2>&1; echo "$? $n $(tail -1 mine/logs/$n.txt)" >> mine/logs/all.lst'
echo "ended: $(wc -l < mine/logs/all.lst)"
grep -v "^0 " mine/logs/all.lst
python - <<'PY'
import re
t = open("mine/logs/all.lst").read()
for w in ("passed", "failed", "skipped", "xfailed", "error"):
    print(w, sum(int(n) for n in re.findall(rf"(\d+) {w}", t)))
PY
grep -h "^FAILED" mine/logs/*.txt | cut -c1-200 | head -20
echo "--- once more, without the seven files of this draft"
rm -f src/populace_dynamics/career_coverage.py src/populace_dynamics/wage_path.py src/populace_dynamics/pay_state.py
for n in $(grep -v "^0 " mine/logs/all.lst | cut -d' ' -f2); do f=$(echo "$F" | while read p; do [ "$(echo $p | tr / - | sed s/.py//)" = "$n" ] && echo $p; done); timeout 200 python -m pytest -q --tb=no -p no:cacheprovider $f | tail -1; done
echo end
