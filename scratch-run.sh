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
M=src/populace_dynamics/open_population/living_marriages.py; S=tests/open_population/test_stream_injection.py
P="python -m pytest -q -vv -p no:cacheprovider -p no:warnings --tb=short"
K="excludes_exactly or only_the_known_registry or every_stream_reader_is"
echo "--- sweep"; timeout 200 python mine/sweep.py 2>&1 | tail -3 | cut -c1-500
$P $S -k "$K" > mine/with.txt 2>&1; mv $M mine/kept.txt; $P $S -k "$K" > mine/without.txt 2>&1; mv mine/kept.txt $M
for f in with without; do tail -1 mine/$f.txt; grep -v ' in [0-9.]*s' mine/$f.txt | sha256sum; echo "named: $(grep -c 'living_marriages\|marital_merge\|yearly_table' mine/$f.txt)"; done
