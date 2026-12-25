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
ours="src/populace_dynamics/mortality_ses/earnings_check.py src/populace_dynamics/mortality_ses/earnings_check_cases.py tests/mortality_ses/test_earnings_check.py"
begun=$SECONDS
sha256sum $ours
python -m black --check --diff $ours 2>&1 | head -60
python -m ruff check --no-cache $ours
python mine/take_out.py check
echo "--- the new tests on the program as it was before"
mkdir ../before && cp -R . ../before/top
cp mine/before_check.txt ../before/top/src/populace_dynamics/mortality_ses/earnings_check.py
cp mine/before_cases.txt ../before/top/src/populace_dynamics/mortality_ses/earnings_check_cases.py
(cd ../before/top && PYTHONPATH=$PWD/src python -m pytest -q --tb=no -p no:warnings -p no:cacheprovider -o tmp_path_retention_policy=none tests/mortality_ses/test_earnings_check.py -k "contradicts_itself or lines_u_and_k or at_most_one_point or goes_past or size_zero or awkward_as or reads_any_rate or show_more_faults or joiners_own" 2>&1 | tail -30)
echo "--- all tests now, $((SECONDS - begun)) seconds in"
python -m pytest -q -p no:warnings -p no:cacheprovider -o tmp_path_retention_policy=none tests/mortality_ses/test_earnings_check.py --durations=8 2>&1 | tail -90
echo "--- the right prints in all years, the wrong tables, the five faults, $((SECONDS - begun)) seconds in"
for part in ratios rates chances "chances per 1,000" wrong; do python mine/long_run.py "$part" > "../long-$part.txt" 2>&1 & done
python mine/faults.py > ../long-zz-faults.txt 2>&1 &
wait
cat ../long-*.txt
echo "--- lines taken out, $((SECONDS - begun)) seconds in"
python mine/take_out.py $((900 - SECONDS + begun))
echo "$((SECONDS - begun)) seconds in all"
