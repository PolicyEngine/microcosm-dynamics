python mine/invent.py || exit 3
T="tests/test_projected_deaths_check.py tests/test_disabled_worker_deaths_check.py"
S="src/populace_dynamics/projected_deaths_check.py src/populace_dynamics/disabled_worker_deaths_check.py scripts/report_disabled_worker_deaths.py"
black --check -l 79 $S $T 2>&1 | tail -3
ruff check --select E,W,F,I,B,UP --ignore E501 --output-format concise $S $T | tail -4
echo "== final code"
for f in $T; do python -m pytest -q --tb=no -p no:warnings $f 2>&1 | grep -E '^FAILED|^ERROR|passed|failed' | cut -c1-130; done
python mine/same.py
cp -r src keep_src
cp old/src/populace_dynamics/*_check.py src/populace_dynamics/
echo "== old code"; python mine/same.py
for f in $T; do python -m pytest -q --tb=no -p no:warnings $f 2>&1 | grep -E '^FAILED|^ERROR|passed|failed' > o.txt; tail -1 o.txt; grep -o '::[a-z_0-9A-Z]*' o.txt | sort | uniq -c; done
rm -r src; cp -r keep_src src
echo "== the old pair put back"; python mine/pair.py
python -m pytest -q --tb=no -p no:warnings tests/test_disabled_worker_deaths_check.py 2>&1 | grep -oE '^FAILED.*::[a-z_0-9A-Z]*|.*passed.*' | sort | uniq -c
