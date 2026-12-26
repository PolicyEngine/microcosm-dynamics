export PYTHONPATH=$PWD/src:$PWD
seq 1 26 | timeout 900 xargs -P 4 -I{} python -B mine/earlier.py {} 2>&1 | cut -c1-170
