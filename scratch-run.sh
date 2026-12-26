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
F="src/populace_dynamics/track_b/ret_years.py src/populace_dynamics/baselines/labelled_run.py tests/test_track_b_ret_years.py tests/baselines/test_labelled_run.py"
# A stand-in for a document that this copy leaves out: only its header counts here.
mkdir -p docs/design
python - <<'P'
import json
head = {"specification": "stand-in", "version": "0", "status": "proposed"}
open("docs/design/urban2010_cola_comparison.md", "w").write("## 21. Machine-readable parameter block\n\n```json\n" + json.dumps(head) + "\n```\n")
P
black -q --check -l 79 $F && echo black ok || black -q --diff -l 79 $F | head -30
ruff check --no-cache --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' $F | tail -8
for f in tests/test_track_b_ret_years.py tests/baselines/test_labelled_run.py tests/baselines/test_invented_smoke.py; do
  echo "== $f"
  timeout 330 python -B -m pytest -q -p no:cacheprovider -p no:warnings --tb=line -rf $f 2>&1 | cut -c1-260 | tail -14
done
PYTHONPATH=$PWD/src:$PWD timeout 120 python -B mine/probe.py 2>&1 | grep -v "^ok" | tail -20; PYTHONPATH=$PWD/src:$PWD timeout 120 python -B mine/probe.py 2>/dev/null | grep -c "^ok"
timeout 600 python -B mine/faults.py | cut -c1-170
