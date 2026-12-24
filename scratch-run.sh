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
mkdir -p mine/old/tests mine/out mine/tmp
cp tests/test_joined_run_invented.py mine/old/tests/
export TMPDIR=$PWD/mine/tmp TOP=$PWD
show() { ( flock 9; echo "##### $1, exit $2, after $SECONDS seconds"; cut -c1-300 "$3" | tail -$4 ) 9> $TOP/mine/lock; }
new="changed_later or left_out_at_full_age or is_the_one_asked or whose_care_of_a_child or refused_december or refused_november or is_worked_out or each_award or every_history or never_mixes or with_a_small_child or hides_no_record or without_a_later_birth or change_of_law_can_link or same_law_twice or miss_no_row or test_readme"
style() { black --line-length 79 --check scripts tests; echo "black exit $?"; ruff check --no-cache --isolated --select E,W,F,I,B,UP --ignore E501 --line-length 79 --config 'lint.isort.known-first-party=["populace_dynamics"]' scripts tests; echo "ruff exit $?"; sha256sum scripts/joined_run_invented/* tests/*.py; }
style > mine/out/0.txt 2>&1; show "style and hashes" 0 mine/out/0.txt 30
(timeout 1000 python mine/drawn.py mine/old/scripts scripts tests 404 2000 2 780 > mine/out/2.txt 2>&1; show "drawn books" $? mine/out/2.txt 120) &
(timeout 600 python -m pytest -q -p no:cacheprovider --durations=5 -rf tests > mine/out/1.txt 2>&1; show "the tests" $? mine/out/1.txt 30
 timeout 640 python mine/faults.py 2 > mine/out/3.txt 2>&1; show "faults" $? mine/out/3.txt 40) &
( { timeout 300 python scripts/joined_run_invented/run.py > mine/new.txt 2>&1; echo "exit $?" >> mine/new.txt
 timeout 300 python mine/old/scripts/joined_run_invented/run.py > mine/old.txt 2>&1; echo "exit $?" >> mine/old.txt
 wc -l mine/old.txt mine/new.txt; diff mine/old.txt mine/new.txt; echo "diff exit $?"; timeout 400 python mine/rows.py mine/old/scripts scripts; } > mine/out/4.txt 2>&1; show "run.py and its rows, old and new" $? mine/out/4.txt 60
 cd mine/old && timeout 400 python -m pytest -q -p no:cacheprovider -p no:warnings --tb=no -rfp tests -k "$new" > $TOP/mine/out/5.txt 2>&1; grep "^FAILED\|^PASSED\|passed\|failed" $TOP/mine/out/5.txt | cut -c44- > $TOP/mine/out/6.txt; show "new tests on the old program" 0 $TOP/mine/out/6.txt 60) &
wait
