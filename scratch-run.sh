set -x
F=scripts/track_b_b0_2_counts.py; T=tests/test_track_b_b0_2_counts.py
python -m pytest -q $T tests/test_track_b_b0_2_exclusions.py -ra --durations=3; a=$?
python -m black --check -l 79 $F $T; b=$?
python -m ruff check $F $T; c=$?
python scripts/count_test_tiers.py; e=$?
git diff --stat; grep -n track_b_b0_2_counts tests/tier_counts.json
cp $F /tmp/good.py
cat > /tmp/plant.py <<'PY'
import sys, pathlib
f = pathlib.Path("scripts/track_b_b0_2_counts.py"); s = pathlib.Path("/tmp/good.py").read_text()
old = '    person_wave = person_wave[person_wave["person_id"].notna()]\n'
assert s.count(old) == 1
new = {
    "control": old + "    # A comment.\n",
    "waves": '    person_wave = person_wave[person_wave["person_id"].notna() | ~person_wave["period"].isin([2013, 2015])]\n',
    "sequences": '    person_wave = person_wave[person_wave["person_id"].notna() | (person_wave["sequence"] > 20)]\n',
}[sys.argv[1]]
f.write_text(s.replace(old, new))
PY
for n in control waves sequences; do
  python /tmp/plant.py $n; python -m pytest -q $T -k "two_unnamed or without_an_interview" --tb=no -rf | tail -14; echo "planted $n: exit ${PIPESTATUS[0]}"
done
cp /tmp/good.py $F
echo "codes tests $a black $b ruff $c count $e"
[ $((a+b+c+e)) = 0 ]
