python - <<'EOF_KEEP' || exit 99
import json, os, shutil, subprocess
told = json.load(open("mine/told.json"))
for sha, paths in told["old"].items():
    subprocess.run(["git", "fetch", "-q", "--depth", "1", "origin", sha], check=True)
    for path in paths:
        found = subprocess.run(["git", "show", f"FETCH_HEAD:{path}"], capture_output=True)
        if found.returncode == 0:
            os.makedirs(os.path.dirname("old/" + path), exist_ok=True); open("old/" + path, "wb").write(found.stdout)
keep = set(told["keep"])
every = [p for p in subprocess.run(["git", "ls-files", "-z"], capture_output=True, text=True, check=True).stdout.split("\0") if p]
gone = [p for p in every if p not in keep and not p.startswith("mine/")]
for p in gone: os.remove(p)
shutil.rmtree(".git")
print(len(every) - len(gone), "files kept,", len(gone), "removed")
EOF_KEEP
export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
A=src/populace_dynamics/award_share_score.py
E=src/populace_dynamics/harness/career_change_score.py
G=src/populace_dynamics/open_population/gate_scoring.py
TA=tests/test_award_share_score.py
TE=tests/harness/test_career_change_score.py
TG=tests/open_population/test_gate_scoring.py
black -q --check -l 79 $A $E $G $TA $TE $TG; echo "black $?"
ruff check --no-cache --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' $A $E $G $TA $TE $TG 2>&1 | tail -5
P="python -m pytest -q -p no:cacheprovider"
for t in $TE $TA tests/income_resources/test_rank_ageing.py $TG; do
  echo "== $t"; $P --tb=short -rs $t > full.txt 2>&1; tail -5 full.txt; grep '^FAILED' full.txt | cut -c1-200 | head
done
cp mine/probe_748.py tests/income_resources/test_probe_748.py
echo "== probe 748"; $P --tb=line -rf tests/income_resources/test_probe_748.py 2>&1 | tail -6; rm tests/income_resources/test_probe_748.py
echo "== new tests on the old modules"
for pair in "$E $TE" "$A $TA" "$G $TG"; do
  set -- $pair; cp $1 keep.py; cp old/$1 $1
  if [ $1 = $G ]; then
    # The old module has no LevelMissing, and takes no levels.
    python - <<'EOF_OLD'
p = "src/populace_dynamics/open_population/gate_scoring.py"
s = open(p).read()
s += "\n\nclass LevelMissing(OpenPopulationError):\n    code = 'LEVEL_MISSING'\n\n\n_with = pass_rates\n\n\ndef pass_rates(plan, noise, *rest, **more):\n    if isinstance(noise, pd.DataFrame):\n        noise = noise.drop(columns=['reference', 'run'], errors='ignore')\n    return _with(plan, noise, *rest, **more)\n"
open(p, "w").write(s)
EOF_OLD
  fi
  timeout 400 $P --tb=no -rf $2 > old.txt 2>&1; tail -1 old.txt
  grep '^FAILED' old.txt | sed -E 's/^FAILED [^:]*::([A-Za-z0-9_]+).*/\1/' | sort | uniq -c
  cp keep.py $1
done
echo "== faults"
timeout 700 python mine/plant.py; echo "faults end $?"
