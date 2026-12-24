set -u
export PYTHONPATH=$PWD/src:$PWD/mine PYTHONWARNINGS=ignore
nproc --all
sha256sum mine/third.py
o=..
part() { name=$1; shift; ( timeout 1000 python "$@"; echo "code $?" ) > $o/$name.txt 2>&1; }
cp -r . ../copy
( cd ../copy; export PYTHONPATH=$PWD/src:$PWD/mine; part planted mine/planted.py ) &
( part cases mine/named_cases.py; part sortings mine/engine_part.py sortings; part disability mine/disability_part.py 2035 9; part chances mine/engine_part.py chances; part crowds mine/crowds.py 1000 3000 420 1 ) &
( part drawn mine/engine_part.py drawn 610000 420; part prints2 mine/compare_prints.py 50000 53000 480 1 ) &
part prints mine/compare_prints.py 10000 14000 930 1 &
wait
show() { echo "##### $1"; tail -c $2 $o/$1.txt; }
show cases 5500; show sortings 1700; show disability 3300; show chances 900
show drawn 900; show crowds 1500; show planted 5200; head -c 2300 $o/prints.txt; echo ...; tail -c 1500 $o/prints.txt
echo "##### prints2"; head -c 420 $o/prints2.txt; echo ...; tail -c 900 $o/prints2.txt
