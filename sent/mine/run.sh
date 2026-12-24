mkdir -p mine/out mine/tmp
export TMPDIR=$PWD/mine/tmp TOP=$PWD
show() { ( flock 9; echo "##### $1, exit $2, after $SECONDS seconds"; cut -c1-300 "$3" | tail -$4 ) 9> $TOP/mine/lock; }
style() { black --line-length 79 --check scripts tests; echo "black exit $?"; ruff check --no-cache --isolated --select E,W,F,I,B,UP --ignore E501 --line-length 79 --config 'lint.isort.known-first-party=["populace_dynamics"]' scripts tests; echo "ruff exit $?"; sha256sum scripts/joined_run_invented/* tests/*.py; }
style > mine/out/0.txt 2>&1; show "style and hashes" 0 mine/out/0.txt 30
new=tests/test_joined_run_invented.py; old=mine/earlier_tests.py
near="refused_november or second_record or after_the_next or settles_november or refused_december or outlasts or test_readme"
(timeout 1000 python -m pytest -q -p no:cacheprovider -rf tests > mine/out/1.txt 2>&1; show "the whole test file" $? mine/out/1.txt 30) &
(timeout 1000 python mine/plant.py mine/a $old first > mine/out/2.txt 2>&1; show "earlier test file, whole, only the first record counts as cut" $? mine/out/2.txt 30) &
(timeout 1000 python mine/plant.py mine/b $old increase > mine/out/3.txt 2>&1; show "earlier test file, whole, the doubt ends at the next increase" $? mine/out/3.txt 30) &
(for f in none first increase; do timeout 300 python mine/plant.py mine/c-$f $new $f -k "$near" > mine/out/4-$f.txt 2>&1; show "tests near the rule, fault: $f" $? mine/out/4-$f.txt 30; done) &
wait
