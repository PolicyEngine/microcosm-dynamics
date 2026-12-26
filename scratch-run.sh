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
F="src/populace_dynamics/trust_fund_feed.py tests/test_trust_fund_feed.py"
T="python -m pytest -q -p no:cacheprovider"
bad=0
for f in trust_fund_feed trust_fund_accounts trust_fund_summary covered_payroll yearly_program_table yearly_program_table_rates; do
  echo "== $f"
  $T --tb=short tests/test_$f.py > mine/$f.txt 2>&1 || bad=1
  grep -E "^FAILED|^ERROR|^E  |passed|failed" mine/$f.txt | cut -c1-200 | tail -15
done
echo "== Black and Ruff"
python -m black -q --check -l 79 $F && echo "Black: yes" || { echo "Black: no"; python -m black -q --diff -l 79 $F | head -40; bad=1; }
python -m ruff check --no-cache --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' $F | tail -20 || bad=1
echo "== new tests on the old module"
cp src/populace_dynamics/trust_fund_feed.py mine/now.txt
cp old/src/populace_dynamics/trust_fund_feed.py src/populace_dynamics/trust_fund_feed.py
$T --tb=line tests/test_trust_fund_feed.py > mine/old.txt 2>&1
grep -E "^FAILED|passed|failed" mine/old.txt | cut -c1-190 | tail -40
cp mine/now.txt src/populace_dynamics/trust_fund_feed.py
echo "== planted faults"
python mine/faults.py > mine/f.txt 2>&1 || bad=1
cat mine/f.txt | tail -25
cmp mine/now.txt src/populace_dynamics/trust_fund_feed.py && echo "module is back"
echo "== lists of files"
for f in scripts/first_estimates_birth_evidence.py tests/tier_counts.json; do echo "$f: $(grep -c trust_fund_feed $f)"; done
exit $bad
