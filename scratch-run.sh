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
set -u
stamp() { echo "== $1 at $SECONDS s"; }
export PYTHONPATH="$PWD/src:$PWD/scripts"
echo "INVENTED DATA - NOT A RESULT"
sha256sum scripts/joined_run_invented/{opening,steps,history,book}.py mine/*.py | cut -c1-90
stamp "the program's rates, 60 households"
timeout 420 python -u mine/seeds.py plain 1 60 4 2>&1 | cut -c1-900
stamp "raised rates, 60 households"
timeout 300 python -u mine/seeds.py busy 101 140 4 2>&1 | cut -c1-900
stamp "who is paid when"
pids=()
for seed in 10 2 9 1; do timeout 380 python -u mine/paid.py $seed > paid-$seed.txt 2>&1 & pids+=($!); done
for pid in "${pids[@]}"; do wait $pid; echo "exit $?"; done
tail -n 4 paid-*.txt | cut -c1-900
stamp "end"
