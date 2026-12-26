export PYTHONPATH=$PWD/src:$PWD DIRECT=1
sha256sum src/populace_dynamics/open_population/origins.py
timeout 200 python mine/cases.py 2>&1 | tail -5
python mine/theirs29.py 2>&1 | cut -c1-110
timeout 600 python mine/mine16.py 2>&1 | cut -c1-110
sha256sum src/populace_dynamics/open_population/origins.py
