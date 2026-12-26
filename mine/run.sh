python mine/invent.py || exit 3
T="tests/test_projected_deaths_check.py tests/test_disabled_worker_deaths_check.py"
S="src/populace_dynamics/projected_deaths_check.py src/populace_dynamics/disabled_worker_deaths_check.py scripts/report_disabled_worker_deaths.py"
black -q --diff -l 79 $S $T 2>&1 | head -60
ruff check --select E,W,F,I,B,UP --ignore E501 --output-format concise $S $T | tail -4
echo "== final code"
for f in $T; do python -m pytest -q --tb=line -p no:warnings $f 2>&1 | grep -E '^FAILED|^ERROR|passed|failed' | cut -c1-170; done
python mine/probe.py
cp -r src keep_src
cp old/src/populace_dynamics/*_check.py src/populace_dynamics/
echo "== old code"; python mine/probe.py | cut -c1-120 | tail -70
for f in $T; do python -m pytest -q --tb=no -p no:warnings $f 2>&1 | grep -E '^FAILED|^ERROR|passed|failed' > o.txt; tail -1 o.txt; grep -o '::[a-z_0-9A-Z]*' o.txt | sort | uniq -c; done
rm -r src; cp -r keep_src src
echo "== faults"; python mine/faults.py
