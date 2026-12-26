export PYTHONPATH=$PWD/src:$PWD
python mine/faults.py 2>&1 | cut -c1-170
