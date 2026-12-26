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
S=src/populace_dynamics/open_population
T=tests/open_population
A="$S/national_start.py $S/joint_run.py $T/test_national_start.py $T/test_joint_run.py"
black -q --diff -l 79 $A | head -40
black -q --check -l 79 $A && echo black ok
ruff check --select E,W,F,I,B,UP --ignore E501 $A | tail -30
for f in national_start joint_run; do
  timeout 420 python -m pytest -q -p no:cacheprovider $T/test_$f.py --maxfail=12 --tb=short --durations=4 2>&1 | grep -v "^\.*  *\[" | tail -40 | cut -c1-200
done
echo "=== planted faults"
timeout 840 python mine/faults.py 2>&1 | cut -c1-420
