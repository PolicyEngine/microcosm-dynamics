export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
set -uo pipefail
bad=0
T=tests/open_population/test_entrant_histories.py
M=src/populace_dynamics/open_population/entrant_histories.py
Q="python -m pytest -q -p no:cacheprovider"
step() { local n=$1; shift; "$@" > step.txt 2>&1; local c=$?; tail -n "$n" step.txt | cut -c1-400; echo "-- code $c"; [ $c -eq 0 ] || bad=1; }
python -c "import sys, numpy, pandas; print(sys.version.split()[0], numpy.__version__, pandas.__version__)"
sha256sum $M $T
echo "== the tests of the piece"; step 60 $Q --tb=short --durations=4 $T
echo "== the second reader's own tests"; step 90 $Q --tb=short --durations=4 mine/test_second_check.py
echo "== format"
step 6 black --check -l 79 $M $T
step 20 ruff check --select E,W,F,I,B,UP --ignore E501 $M $T
step 20 ruff check $M $T
echo "== the faults"; step 60 timeout 600 python mine/faults.py
echo "== the tests of the modules that it calls"
for f in tests/test_entrant_domains.py tests/test_entrant_schedule.py tests/test_track_b_insured_status.py tests/open_population/test_gates.py; do echo $f; step 2 $Q --tb=line $f; done
echo "== two tests that read every source file"
step 3 $Q tests/ss/test_statutory_aime.py::test_the_legacy_convention_is_used_only_where_pinned tests/test_anchor_provenance_erratum.py::test_no_prose_or_code_outside_the_erratum_repeats_an_old_label
echo "== a step failed: $bad"
exit $bad
