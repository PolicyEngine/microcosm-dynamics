# Test files that list the source tree, one by one, each with its own limit.
BARRED="depletion_cut|adjusted_poverty|uniform_cut_track_u|mint8_table_user_guide|m6_projection_engine|minimum_benefits_comparison|urban2010_|boomers2004_|trust_fund_interest_rates|birth_evidence|tier_counts|track_b_b0_2_counts|holdout_registry|parity|epuf|paper"
LIST=$(grep -rlE "rglob\(|glob\(|os\.walk|iter_modules|walk_packages" tests --include='test_*.py' | grep -vE "$BARRED" | xargs grep -lE "src/|populace_dynamics\"|SRC|PACKAGE" | sort)
[ -f tests/test_barred_imports.py ] && LIST="$LIST tests/test_barred_imports.py"
for f in $(echo $LIST | tr ' ' '\n' | sort -u); do
  timeout 40 python -m pytest -q --tb=no -p no:warnings -p no:cacheprovider $f > one.txt 2>&1; code=$?
  echo "$code $f | $(tail -1 one.txt | cut -c1-90)"
  if [ $code = 1 ]; then
    grep -E "^(FAILED|ERROR)" one.txt | cut -c1-150 | head -4
    mkdir -p away; mv src/populace_dynamics/earnings_recorder.py tests/test_earnings_recorder.py away/
    timeout 40 python -m pytest -q --tb=no -p no:warnings -p no:cacheprovider $f > two.txt 2>&1
    echo "     without the two new files: $(tail -1 two.txt | cut -c1-90)"
    mv away/earnings_recorder.py src/populace_dynamics/; mv away/test_earnings_recorder.py tests/
  fi
done
