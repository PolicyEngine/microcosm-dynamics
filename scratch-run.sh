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
export PYTHONPATH=$PWD/src:$PWD
S=scripts/compare_tax_on_benefits_releases.py
T="tests/test_tax_on_benefits_releases.py tests/test_tax_on_benefits_releases_oracle.py"
black -q --diff -l 79 $S $T | head -80
black -q --check -l 79 $S $T && echo "black clean"
ruff check --select E,W,F,I,B,UP --ignore E501 $S $T | tail -30
ruff check $S $T | tail -5
for t in $T tests/test_tax_on_benefits_oracle.py tests/test_section86_oracle.py; do echo "== $t"; python -m pytest -q -p no:cacheprovider --tb=short $t 2>&1 | tail -60 | cut -c1-180; done
mkdir -p new; cp $S new/script.py
cp old/$S $S
echo "== today's tests on the script as it was"
python -m pytest -q -p no:cacheprovider --tb=line tests/test_tax_on_benefits_releases.py 2>&1 | grep -E "^FAILED|passed|failed" | cut -c1-170
cp new/script.py $S
python mine/faults.py
