export PYTHONDONTWRITEBYTECODE=1 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 TMPDIR=$RUNNER_TEMP/t; mkdir -p $TMPDIR
cd scratch/v; mkdir out; df -h . | tail -1
sha256sum three/* tool/* progress/three-check-files/* | cut -c1-16,65- > out/hashes.txt
t() { local s=$SECONDS name=$1; shift; "$@" > out/$name.out 2>&1; code=$?; echo "$name: exit $code after $((SECONDS - s)) s: $(tail -1 out/$name.out | cut -c1-300)"; return $code; }
t test_three python -m pytest -q --basetemp=$TMPDIR/a three/test_three.py; a=$?
t test_own python -m pytest -q -c three/pytest.ini --basetemp=$TMPDIR/b progress/three-check-files/test_own.py; b=$?
# The runner's disk is smaller than the 40 GB that break_steps.py asks for, so the floor is 2 GB here and the file is unchanged.
# The module's name is dropped again, so that each break's tests load their own copy, as they do when the file is run by itself.
t breaks python -c 'import os, sys; sys.path.insert(0, os.path.abspath("three")); import break_steps; del sys.modules["break_steps"]; break_steps.FLOOR = 2e9; sys.argv = ["break_steps.py", "out/three-breaks.jsonl", "2700"]; break_steps.main()'; c=$?
grep -v ' CAUGHT ' out/breaks.out | cut -c1-300 | tail -20
# This disk tells capitals and accents apart, so test_path_spelling skips here and one break can't be caught. It's tried on a Mac.
missed=$(python -c 'import json; print([e["name"] for l in open("out/three-breaks.jsonl") if l.strip() and (e := json.loads(l)).get("step") and e["kind"] != "CAUGHT"])')
echo "not caught: $missed"
[ $c = 1 ] && [ "$missed" = "['names as stored']" ] && c=0
exit $((a + b + c))
