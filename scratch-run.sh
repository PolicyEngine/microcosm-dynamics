export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
M=src/populace_dynamics/open_population/gate_scoring.py
T=tests/open_population/test_gate_scoring.py
python -m black --check -l 79 $M $T mine/faults.py; echo "black $?"
python -m ruff check --select E,W,F,I,B,UP --ignore E501 $M $T; echo "ruff $?"
python -m pytest -q -p no:cacheprovider --tb=short --durations=6 $T; echo "own tests $?"
python -m pytest -q -p no:cacheprovider --tb=short tests/open_population/test_acs_reader.py tests/open_population/test_conventions.py | tail -5; echo "tests of the modules called ${PIPESTATUS[0]}"
python - <<'E'
import sys
import populace_dynamics.open_population.gate_scoring
mine = sorted(m for m in sys.modules if m.startswith("populace_dynamics"))
print("imports:", mine)
assert not any("alignment" in m or m.endswith(".gates") for m in mine)
E
echo "imports $?"
python mine/show_figures.py all; echo "numbers $?"
python mine/faults.py; echo "faults $?"
