export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
MODULE=src/populace_dynamics/harness/career_change_score.py
TESTS=tests/harness/test_career_change_score.py
INVENTORY=tests/test_track_b_exposure_inventory.py
OUT=$(mktemp -d)
python --version; sha256sum $MODULE $TESTS
git ls-files --error-unmatch $MODULE $TESTS && echo "both files are committed here"
black --check -l 79 $MODULE $TESTS; echo "black exit $?"
ruff check --select E,W,F,I,B,UP --ignore E501 $MODULE $TESTS; echo "ruff exit $?"
echo "--- the piece's tests"; python -m pytest -q $TESTS 2>&1 | tail -2; echo "exit ${PIPESTATUS[0]}"
echo "--- called modules"; python -m pytest -q tests/harness/test_moments.py tests/harness/test_epuf_cells.py 2>&1 | tail -1; echo "exit ${PIPESTATUS[0]}"
( timeout -s INT 700 python -m pytest -q --tb=no -rf --durations=3 -p no:cacheprovider $INVENTORY > $OUT/inventory.txt 2>&1; echo "exit $?" >> $OUT/inventory.txt ) &
echo "--- other tests that walk the tree"
SEEN="test_statutory_aime|test_anchor_provenance_erratum|registry_compatibility|baselines/test_isolation|test_mermin_report_title|test_u2_scripts|test_stream_injection|test_track_b_exposure_inventory|birth_evidence_artifact"
grep -rlE "rglob\(|ls-files|os\.walk\(|glob\(\"\*\*" tests --include=*.py | grep -vE "$SEEN" | sort > $OUT/list.txt; wc -l < $OUT/list.txt
END=$((SECONDS + 480))
while read -r t; do
  if [ $SECONDS -ge $END ]; then echo "not run for lack of time: $t"; continue; fi
  timeout 90 python -m pytest -q --tb=no -rf -p no:warnings -p no:cacheprovider "$t" > $OUT/one.txt 2>&1; code=$?
  if [ $code -eq 0 ]; then echo "pass $t"; else echo "exit $code $t"; grep -E '^FAILED|^ERROR|passed|failed' $OUT/one.txt | sed 's/ - .*//' | head -5; echo "$t" >> $OUT/bad.txt; fi
done < $OUT/list.txt
wait
echo "--- the inventory's tests"; grep -E '^FAILED|^ERROR|passed|failed|exit|s call|s setup' $OUT/inventory.txt | sed 's/ - .*//' | tail -15
grep -q '^exit 0' $OUT/inventory.txt || echo $INVENTORY >> $OUT/bad.txt
if [ -s $OUT/bad.txt ]; then
  echo "--- the same without the new files"
  git rm -q --cached $MODULE $TESTS; mkdir $OUT/aside; mv $MODULE $TESTS $OUT/aside/
  while read -r t; do [ $SECONDS -ge 960 ] && break; echo "$t"; timeout 120 python -m pytest -q --tb=no -rf -p no:warnings -p no:cacheprovider "$t" 2>&1 | grep -E '^FAILED|^ERROR|passed|failed' | sed 's/ - .*//' | tail -5; echo "exit ${PIPESTATUS[0]}"; done < $OUT/bad.txt
fi
echo "end"
