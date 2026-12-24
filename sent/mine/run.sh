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
