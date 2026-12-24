python - <<'EOF_KEEP' || exit 99
import os, shutil, subprocess
keep = set(open("sent/keep.txt").read().split("\n"))
every = [p for p in subprocess.run(["git", "ls-files", "-z"], capture_output=True, text=True, check=True).stdout.split("\0") if p]
gone = [p for p in every if p not in keep and not p.startswith("sent/")]
for p in gone: os.remove(p)
shutil.rmtree(".git")
shutil.copytree("sent/over", ".", dirs_exist_ok=True)
if os.path.isdir("sent/mine"): shutil.move("sent/mine", "mine")
shutil.rmtree("sent")
print(len(every) - len(gone), "files kept,", len(gone), "removed")
EOF_KEEP
export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
S=src/populace_dynamics/from_2024; T=tests/from_2024
sha256sum $S/in_payment.py $S/widowing.py $S/runner.py | cut -c1-16,65-
echo "== new seeds, and own disability benefits that end"
timeout 500 python mine/second.py 3000 3000 2>&1 | cut -c1-300; echo "$SECONDS s"
echo "== the tests on the mended modules"
cp $S/in_payment.py $S/widowing.py /tmp/
python mine/apply.py && black --quiet --line-length 79 $S/in_payment.py $S/widowing.py
diff /tmp/widowing.py $S/widowing.py; diff /tmp/in_payment.py $S/in_payment.py
ruff check --no-cache --isolated --select E,W,F,I,B,UP --ignore E501 --line-length 79 --config 'lint.isort.known-first-party=["populace_dynamics"]' $S
mkdir -p data/external/fr_2026_21796 && cp -r mine/data/external/fr_2026_21796/* data/external/fr_2026_21796/
timeout 500 python -m pytest $T -q -p no:cacheprovider --tb=line -rfE 2>&1 | grep -v "^/" | cut -c1-260 | tail -40
echo "== the mended modules by couples"; timeout 200 python -c "
import sys; sys.path.insert(0, 'mine')
from law_homes import couples
off, asked = couples(2000, 8, verbose=False); print('over 50 cents:', {k: len(v) for k, v in off.items()}, 'of', sum(asked.values()))"
echo "$SECONDS s"
