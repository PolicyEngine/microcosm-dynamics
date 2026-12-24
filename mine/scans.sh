# Tests that read the whole tree: with the new files, and, where one fails, without them.
MODULE=src/populace_dynamics/harness/career_change_score.py
TESTS=tests/harness/test_career_change_score.py
one() { timeout 100 python -m pytest -q --tb=no -rf -p no:warnings "$1" 2>&1 | grep -E '^FAILED|^ERROR|passed|failed|error' | cut -c1-160 | tail -12; echo "   exit ${PIPESTATUS[0]}"; return 0; }
for t in tests/ss/test_statutory_aime.py tests/test_anchor_provenance_erratum.py tests/test_registry_compatibility.py tests/test_gate2b_registry_compatibility.py tests/baselines/test_isolation.py tests/test_mermin_report_title.py tests/track_u2/test_u2_scripts.py tests/open_population/test_stream_injection.py tests/test_track_b_exposure_inventory.py; do
  echo "## $t"; one $t > scan.txt; cat scan.txt
  if ! grep -q 'exit 0' scan.txt; then
    mkdir -p aside; mv $MODULE $TESTS aside/
    echo "   -- without the new files:"; one $t
    mv aside/career_change_score.py $MODULE; mv aside/test_career_change_score.py $TESTS
  fi
done
