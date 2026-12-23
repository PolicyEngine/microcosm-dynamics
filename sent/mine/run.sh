python -c 'import sys, numpy, pandas; print(sys.version.split()[0], numpy.__version__, pandas.__version__, sys.platform)'
python -c 'import pyarrow; print("pyarrow", pyarrow.__version__)' 2>/dev/null || echo "no pyarrow"
echo "== black"
black -q --diff faults/show.py faults/plant.py
black -q faults/show.py faults/plant.py; echo "black $?"
ruff check --no-cache --output-format concise faults/show.py faults/plant.py; echo "ruff $?"
sha256sum faults/show.py faults/plant.py faults/faults.json
echo "== show"
SECONDS=0
python faults/show.py > mine/show.txt 2>&1; echo "exit $? after $SECONDS s"
tail -n 1 mine/show.txt
grep -vE '(accepts|refuses|answers|crashes|chains|words)$' mine/show.txt | head -20 | cut -c1-300
python mine/trial.py
echo "== every fault on the small test file"
SECONDS=0
python faults/plant.py mine/all.tsv small=mine/test_small.py > /dev/null 2>&1; echo "exit $? after $SECONDS s"
cut -f2 mine/all.tsv | sort | uniq -c
grep -w error mine/all.tsv
exit 0
