mkdir -p mine/out mine/tmp
export TMPDIR=$PWD/mine/tmp TOP=$PWD
show() { ( flock 9; echo "##### $1, exit $2, after $SECONDS seconds"; cut -c1-300 "$3" | tail -$4 ) 9> $TOP/mine/lock; }
style() { black --line-length 79 --check scripts tests; echo "black exit $?"; ruff check --no-cache --isolated --select E,W,F,I,B,UP --ignore E501 --line-length 79 --config 'lint.isort.known-first-party=["populace_dynamics"]' scripts tests; echo "ruff exit $?"; sha256sum scripts/joined_run_invented/* tests/*.py; }
style > mine/out/0.txt 2>&1; show "style and hashes" 0 mine/out/0.txt 30
(timeout 1100 python mine/drawn.py mine/old/scripts scripts tests 405 420 3 1000 > mine/out/2.txt 2>&1; show "drawn books" $? mine/out/2.txt 120) &
(timeout 700 python -m pytest -q -p no:cacheprovider -rf tests > mine/out/1.txt 2>&1; show "the tests" $? mine/out/1.txt 30) &
wait
