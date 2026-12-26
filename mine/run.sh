set -u
python -B -W ignore mine/hand.py 2>&1 | tail -90 | cut -c1-190
echo "--- new tests on the code before my repair"
for t in two_ratio_mortality_check survey_exposure banded_mortality; do
  python -B -m pytest -q -p no:cacheprovider -p no:warnings --tb=line tests/test_$t.py > log.txt 2>&1; echo "$t: $(tail -1 log.txt)"; grep -E '^(FAILED|ERROR)' log.txt | cut -c1-200
done
