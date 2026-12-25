export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
export HYPOTHESIS_STORAGE_DIRECTORY=$PWD/../hyp
F="src/populace_dynamics/axiom_benefit_bridge.py src/populace_dynamics/income_resources/pension_cola.py src/populace_dynamics/income_resources/ssi/year_overrides.py src/populace_dynamics/income_resources/ssi/runner.py src/populace_dynamics/mortality_ses src/populace_dynamics/open_population/alignment.py tests/test_axiom_benefit_bridge.py tests/income_resources/test_pension_cola.py tests/income_resources/test_ssi_year_overrides.py tests/income_resources/test_ssi_parameters.py tests/open_population/test_alignment.py tests/open_population/test_alignment_controls.py tests/mortality_ses"
nproc; python --version
black --check -l 79 $F; echo "black $?"
ruff check --select E,W,F,I,B,UP --ignore E501 $F; echo "ruff $?"
python mine/plant.py mine/cases.py; echo "plant $?"
suite() { n=$1; shift; mkdir -p ../t$n; TMPDIR=$PWD/../t$n timeout 780 python -m pytest -q --tb=short -p no:cacheprovider --basetemp=../t$n/base "$@" > ../s$n.txt 2>&1; echo "suite $n exit $?" >> ../s$n.txt; }
suite 1 tests/open_population &
suite 2 tests/mortality_ses tests/test_axiom_benefit_bridge.py &
suite 3 tests/income_resources &
wait
for n in 1 2 3; do echo "== suite $n"; grep -E "^(FAILED|ERROR)" ../s$n.txt | head -20; tail -3 ../s$n.txt; done
