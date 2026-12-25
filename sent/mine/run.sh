set -u
export PYTHONPATH=$PWD/src:$PWD/mine PYTHONWARNINGS=ignore
o=$PWD/../out; mkdir -p $o
sha256sum src/populace_dynamics/mortality_ses/earnings_*.py mine/fourth.py | cut -c 1-16,65-130
cp -r . ../copy
part() { name=$1; most=$2; shift 2; ( timeout $most python "$@" 2>&1; echo "code $?" ) > $o/$name.txt; echo "##### $name"; tail -c ${KEEP:-2300} $o/$name.txt; }
KEEP=9500 part corrected 90 mine/corrected.py
KEEP=700 part wrong3 40 mine/wrong3.py
part first 260 mine/two_kinds.py first 400000 190
part second 320 mine/two_kinds.py second 0 240
part crowds1 180 mine/crowds2.py first 20000 110
part crowds2 180 mine/crowds2.py second 0 110
part engine 220 mine/engine3.py hand 50 60
( cd ../copy; export PYTHONPATH=$PWD/src:$PWD/mine; KEEP=4000 part faults 240 mine/planted2.py 0 1 2 3 5 )
