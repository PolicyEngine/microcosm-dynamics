set -x
T=tests/test_count_test_tiers.py; S=scripts/count_test_tiers.py; P=tests/test_tier_policy.py
python -m pytest -q $T; a=$?
python -m black --check -l 79 $T $S $P; b=$?
python -m ruff check $T $S $P; c=$?
cp $S /tmp/script.py; cp $P /tmp/policy.py; cp $T /tmp/tests.py; missed=0
fault() {  # NAME FILE OLD NEW TEST: the named test has to fail
  python - "$2" "$3" "$4" <<'PY' || exit 97
import sys
p, old, new = sys.argv[1:]
s = open(p).read()
assert s.count(old) == 1, (old, s.count(old))
open(p, "w").write(s.replace(old, new))
PY
  python -m pytest -q $T -p no:cacheprovider > /tmp/one.txt 2>&1
  if grep -q "^FAILED .*$5" /tmp/one.txt; then echo "caught: $1"; else echo "MISSED: $1"; missed=$((missed+1)); fi
  grep "^FAILED" /tmp/one.txt | cut -c1-110
  cp /tmp/script.py $S; cp /tmp/policy.py $P; cp /tmp/tests.py $T
}
fault "control, a comment (must be MISSED)" $S '    import pytest

    os.chdir' '    import pytest  # noted

    os.chdir' test_
fault "unknown options pass beside --totals" $S '    args = parser.parse_args()' '    args, other = parser.parse_known_args()
    if other and not args.totals:
        parser.error("unknown")' 'stop_before_pytest'
fault "no tier lines with --totals" $S '    print(*(f"{tier}: {totals[tier]:,}" for tier in TIERS), sep="\n")' '    if not args.totals:
        print(*(f"{tier}: {totals[tier]:,}" for tier in TIERS), sep="\n")' 'test_totals_writes_nothing'
fault "help without a description" $S '        description=__doc__,
' '' 'stop_before_pytest'
fault "help without the option's own words" $S 'help="print totals, write nothing"' 'help="something"' 'stop_before_pytest'
fault "a missing parent package is raised again" $S '    except ModuleNotFoundError:
        return False' '    except ModuleNotFoundError as error:
        if error.name == "populace":
            raise
        return False' 'test_counts_where_no_populace_package'
fault "a module that differs has no name" $P '    drift = {
        module: {' '    drift = {
        "a module": {' 'test_policy_fails_on_an_empty_tier.modules2'
echo "missed $missed (the control makes 1)"
python scripts/count_test_tiers.py; e=$?
git diff --stat; grep -n test_count_test_tiers tests/tier_counts.json
echo "codes tests $a black $b ruff $c count $e"
[ $((a+b+c+e)) = 0 ] && [ $missed = 1 ]
