M=src/populace_dynamics/joined/abroad_paid.py
cp $M clean.txt
timeout 420 python mine/probe.py 2>&1 | tail -60
timeout 720 python mine/plant.py
cmp $M clean.txt && echo "clean again"
