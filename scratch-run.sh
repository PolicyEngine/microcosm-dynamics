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
rm src/populace_dynamics/joined/abroad_paid.py tests/joined/test_abroad_paid.py
grep -rl abroad_paid src tests scripts docs 2>/dev/null | head
for f in price_group payments lives_book; do
  echo "== $f"; timeout 420 python -m pytest -q -p no:cacheprovider --tb=short tests/joined/test_$f.py > o.txt 2>&1
  grep -E "^(FAILED|ERROR|E  )" o.txt | cut -c1-200 | head -14; tail -1 o.txt
done
ls scripts | head -20
