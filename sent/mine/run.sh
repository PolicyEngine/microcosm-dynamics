set -u
export PYTHONPATH=$PWD/src:$PWD/mine PYTHONWARNINGS=ignore
o=$PWD/../out; mkdir -p $o
sha256sum src/populace_dynamics/mortality_ses/earnings_*.py mine/fourth.py | cut -c 1-16,65-130
cp -r . ../copy
part() { name=$1; most=$2; shift 2; ( timeout $most python "$@" 2>&1; echo "code $?" ) > $o/$name.txt; echo "##### $name"; tail -c ${KEEP:-2600} $o/$name.txt; }
KEEP=9500 part corrected 60 mine/corrected.py
part first 90 mine/two_kinds.py first 400000 40
part second 90 mine/two_kinds.py second 0 40
part crowds1 100 mine/crowds2.py first 20000 40
part crowds2 100 mine/crowds2.py second 0 40
part engine 200 mine/engine3.py hand 40 40
KEEP=1200 part wrong 200 mine/engine_part.py wrong
KEEP=1500 part sortings 200 mine/engine_part.py sortings
( cd ../copy; export PYTHONPATH=$PWD/src:$PWD/mine; part faults 260 mine/planted2.py 0 1 5 )
part right 420 mine/engine3.py right
