export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
set -uo pipefail
bad=0
T=tests/open_population/test_entrant_histories.py
M=src/populace_dynamics/open_population/entrant_histories.py
Q="python -m pytest -q -p no:cacheprovider"
python -c "import sys, numpy, pandas; print(sys.version.split()[0], numpy.__version__, pandas.__version__)"
sha256sum $M $T
echo "== the new tests"
$Q --tb=short --durations=6 $T 2>&1 | tail -c 7000 || bad=1
echo "== format"
black --version; black --check -l 79 $M $T || bad=1
ruff check --select E,W,F,I,B,UP --ignore E501 $M $T || bad=1
ruff check $M $T || bad=1
echo "== the faults"
python mine/faults.py || bad=1
echo "== the tests of the modules that it calls"
$Q tests/test_entrant_domains.py tests/test_entrant_schedule.py tests/test_track_b_insured_status.py tests/open_population/test_gates.py 2>&1 | tail -4 || bad=1
echo "== two tests that read every source file"
$Q tests/ss/test_statutory_aime.py::test_the_legacy_convention_is_used_only_where_pinned tests/test_anchor_provenance_erratum.py::test_no_prose_or_code_outside_the_erratum_repeats_an_old_label 2>&1 | tail -4 || bad=1
echo "== a step failed: $bad"
exit $bad
