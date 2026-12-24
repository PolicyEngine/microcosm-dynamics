mkdir -p mine/old/tests mine/out
cp tests/test_joined_run_invented.py mine/old/tests/
export TMPDIR=$PWD/mine/tmp && mkdir -p $TMPDIR
new="changed_later or left_out_at_full_age or is_the_one_asked or every_history or never_mixes or with_a_small_child or is_priced_is_asked or hides_no_record or without_a_later_birth or change_of_law_can_link or same_law_twice or miss_no_row or test_readme"
(python -m pytest -q -p no:cacheprovider --durations=12 tests > mine/out/1-new-tests.txt 2>&1; echo "exit $?" >> mine/out/1-new-tests.txt) &
(cd mine/old && python -m pytest -q -p no:cacheprovider --tb=line -rf tests -k "$new" > ../out/2-tests-on-the-old-program.txt 2>&1; echo "exit $?" >> ../out/2-tests-on-the-old-program.txt) &
(python mine/drawn.py mine/old/scripts scripts tests 20261224 40 1 > mine/out/4-drawn.txt 2>&1; echo "exit $?" >> mine/out/4-drawn.txt) &
(python scripts/joined_run_invented/run.py > mine/new.txt 2>&1; echo "exit $?" >> mine/new.txt
 python mine/old/scripts/joined_run_invented/run.py > mine/old.txt 2>&1; echo "exit $?" >> mine/old.txt
 { wc -l mine/old.txt mine/new.txt; diff mine/old.txt mine/new.txt; echo "diff exit $?"; python mine/rows.py mine/old/scripts scripts; } > mine/out/3-run.txt 2>&1) &
wait
black --line-length 79 --check scripts tests > mine/out/5-style.txt 2>&1; echo "black exit $?" >> mine/out/5-style.txt
ruff check --no-cache --isolated --select E,W,F,I,B,UP --ignore E501 --line-length 79 --config 'lint.isort.known-first-party=["populace_dynamics"]' scripts tests >> mine/out/5-style.txt 2>&1; echo "ruff exit $?" >> mine/out/5-style.txt
python mine/faults.py 4 > mine/out/6-faults.txt 2>&1; echo "exit $?" >> mine/out/6-faults.txt
for f in mine/out/*.txt; do echo "##### $f"; cut -c1-420 $f | tail -60; done
