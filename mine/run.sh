export PYTHONPATH=$PWD/src:$PWD
CH="src/populace_dynamics/aligned_run.py src/populace_dynamics/baselines/base.py src/populace_dynamics/baselines/common2026.py src/populace_dynamics/income_resources/ssi/records.py src/populace_dynamics/income_resources/ssi/year_overrides.py src/populace_dynamics/open_population/alignment.py src/populace_dynamics/open_population/exits.py src/populace_dynamics/open_population/harness.py src/populace_dynamics/open_population/live_fertility.py"
TCH="tests/baselines/test_age_footing.py tests/baselines/test_baseline_invariants.py tests/income_resources/test_ssi_year_overrides.py tests/open_population/test_live_fertility.py tests/open_population/test_later_generations.py tests/open_population/test_marital_merge.py tests/open_population/test_stream_injection.py tests/test_aligned_run.py tests/test_axiom_benefit_bridge.py"
ALL=$(find tests -name 'test_*.py' | sort)
echo "--- style"
black -q --diff -l 79 $CH $TCH | grep -E "^[-+@]" | head -40; black -q --check -l 79 $CH $TCH && echo black clean
ruff check --select E,W,F,I,B,UP --ignore E501 $CH $TCH | tail -20
echo "--- all test files"
one() { python -m pytest -q -p no:cacheprovider --tb=line "$1" > "logs/$(echo $1 | tr / _).txt" 2>&1; echo "$1: $(tail -1 "logs/$(echo $1 | tr / _).txt")"; }
mkdir -p logs; export -f one
echo $ALL | tr ' ' '\n' | timeout 420 xargs -P 4 -I{} bash -c 'one {}'
grep -hE '^(FAILED|ERROR)' logs/*.txt | cut -c1-230 | head -40
echo "--- faults"
timeout 620 python mine/faults.py
echo "--- the reviewed code under the new tests"
timeout 150 python mine/faults.py old | cut -c1-120 | head -70
