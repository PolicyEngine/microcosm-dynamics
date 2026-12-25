export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
F="tests/known_answers"
echo "== format"
black --check -l 79 $F 2>&1 | tail -3; echo "black $?"
ruff check --select E,W,F,I,B,UP --ignore E501 $F | tail -20; echo "ruff $?"
echo "== the new tests, as they will run in the project"
python -m pytest $F -q --tb=short -p no:cacheprovider --junitxml=mine/out.xml > mine/said.txt 2>&1; echo "pytest $?"; tail -12 mine/said.txt | cut -c1-300
python mine/words.py mine/out.xml
echo "== the same with five more seeds; a mark that doesn't hold fails"
for seed in 1 2 3 4 5; do
  SEED=$seed PYTHONPATH="src:mine:$PWD" timeout 900 python -m pytest -p other_seeds $F --ignore $F/test_feed.py -q --tb=line -rfE -p no:cacheprovider > mine/seed$seed.txt 2>&1 &
done
wait
for seed in 1 2 3 4 5; do
  echo "-- seed $seed"; grep -E "^(FAILED|ERROR)|passed|failed" mine/seed$seed.txt | cut -c1-400
done
