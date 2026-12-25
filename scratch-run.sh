export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
F=tests/known_answers
echo "== format"
black --check -l 79 $F 2>&1 | tail -1
ruff check --select E,W,F,I,B,UP --ignore E501 $F | tail -3
nproc
echo "== my own tests, and the tests as the project runs them"
cp mine/test_own.py tests/test_own_mine.py
python -m pytest tests/test_own_mine.py -q --tb=line -p no:cacheprovider -s 2>&1 | tail -16 | cut -c1-260 &
(python -m pytest $F -q --tb=no -p no:cacheprovider --durations=4 2>&1 | tail -9 | cut -c1-200) > mine/all.txt &
timeout 900 python mine/causes.py 250 > mine/causes.txt 2>&1 &
timeout 1000 python -u mine/plant.py 3 > mine/plant.txt 2>&1 &
wait
cat mine/all.txt
echo "== planted faults and repairs"; cut -c1-900 mine/plant.txt | tail -40
echo "== causes"; sed -n '/^##/,$p' mine/causes.txt | head -c 12500; grep -c . mine/causes.txt
