export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
GB=src/populace_dynamics/estimates/group_breakdown.py; AP=src/populace_dynamics/estimates/cola_age_profile.py; T=tests/group_breakdowns/test_respondents.py
mkdir -p mine/main mine/new mine/logs
cp $GB $AP mine/main/; python mine/check.py main
patch -s -p1 < mine/draft.patch; python mine/check.py draft
echo "--- the draft before, new tests"
python -m pytest -q -rf --tb=line -p no:cacheprovider $T | grep -vE "^E  |^/home" | tail -14 | cut -c1-220
python mine/tables.py
patch -s -p1 < mine/new.patch; python mine/check.py new; cp $GB $AP mine/new/
echo "--- the draft now"
python -m pytest -q -rf --tb=short -p no:cacheprovider $T | tail -14
python mine/tables.py
echo "--- black, ruff"
F="$GB $AP src/populace_dynamics/group_breakdowns/respondents.py $T"
black --check -l 79 $F || black --diff -q -l 79 $F; ruff check --select E,W,F,I,B,UP --ignore E501 $F
echo "--- planted"
python mine/plant.py mine/plants.json; python mine/check.py new
echo "--- callers"
C="$( (grep -rlE "group_breakdown|cola_age_profile" tests --include='test_*.py'; ls tests/group_breakdowns/test_*.py) | sort -u | grep -vE "adjusted_poverty|uniform_cut_track_u|depletion_cut|birth_evidence|minimum_benefits_comparison|urban2010_|boomers2004_|test_respondents")"
echo "files: $(echo "$C" | wc -l)"
echo "$C" | timeout 700 xargs -P 4 -I{} sh -c 'n=$(echo {} | tr / - | sed s/.py//); python -m pytest -q -rfE --tb=no -p no:cacheprovider --basetemp=mine/tmp-$n {} > mine/logs/$n.txt 2>&1; echo "$? {} $(tail -1 mine/logs/$n.txt)" >> mine/logs/all.lst'
echo "ended: $(wc -l < mine/logs/all.lst)"
python - <<'PY'
import re
t = open("mine/logs/all.lst").read()
for w in ("passed", "failed", "skipped", "xfailed", "error"):
    print(w, sum(int(n) for n in re.findall(rf"(\d+) {w}", t)))
PY
grep -v "^0 " mine/logs/all.lst | cut -c1-200
grep -hE "^(FAILED|ERROR)" mine/logs/*.txt | cut -d' ' -f2 | sort > mine/failed_new.txt
if [ -s mine/failed_new.txt ]; then
  echo "--- the same files on the main branch"
  cp mine/main/group_breakdown.py $GB; cp mine/main/cola_age_profile.py $AP
  timeout 250 python -m pytest -q -rfE --tb=no -p no:cacheprovider $(cut -d: -f1 mine/failed_new.txt | sort -u) > mine/main.txt 2>&1; tail -1 mine/main.txt
  grep -E "^(FAILED|ERROR)" mine/main.txt | cut -d' ' -f2 | sort > mine/failed_main.txt
  diff mine/failed_new.txt mine/failed_main.txt && echo "the same tests fail"
  cat mine/failed_new.txt | cut -c1-160
fi
echo end
