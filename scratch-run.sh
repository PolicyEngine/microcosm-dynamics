export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
F="$(ls tests/test_track_b_gross_benefits*.py tests/test_track_b_insured_status*.py tests/test_track_b_arf*.py)"
mkdir -p mine/logs
echo "files: $(echo "$F" | wc -l)"
echo "$F" | timeout 1080 xargs -P 4 -I{} sh -c 'n=$(basename {} .py); python -m pytest -q -rf --tb=line -p no:cacheprovider --basetemp=mine/tmp-$n {} > mine/logs/$n.txt 2>&1; echo "$? $n $(tail -1 mine/logs/$n.txt)" >> mine/logs/all.lst'
echo "ended: $(wc -l < mine/logs/all.lst)"
grep -v "^0 " mine/logs/all.lst
python - <<'PY'
import re
t = open("mine/logs/all.lst").read()
for w in ("passed", "failed", "skipped", "xfailed", "error"):
    print(w, sum(int(n) for n in re.findall(rf"(\d+) {w}", t)))
PY
grep -h "^FAILED" mine/logs/*.txt | cut -c1-200 | head -20
echo end
