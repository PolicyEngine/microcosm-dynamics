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
M=src/populace_dynamics/joined/abroad_paid.py; T=tests/joined/test_abroad_paid.py
python -m black --check --diff -q -l 79 $M $T | head -60; echo "black ${PIPESTATUS[0]}"
python -m ruff check --no-cache --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' --output-format concise $M $T | tail -15
one() { echo "$1: $(timeout $2 python -m pytest -q -p no:cacheprovider --tb=line $1 2>&1 | tail -4 | tr '\n' ' ')"; }
one $T 400
for f in run_calendar yearly_table payments lives_book; do one tests/joined/test_$f.py 200; done
one tests/joined/test_price_group.py 420
cp $M clean.txt
sed -i 's/^    _check_nothing_lost(payments, split)$/    pass/' $M; cmp -s $M clean.txt && echo "no fault planted"
python -m pytest -q -p no:cacheprovider --tb=no $T -k "last_check or lost_row" 2>&1 | tail -3
cp clean.txt $M
