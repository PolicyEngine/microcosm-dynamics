date -u
echo "--- the comparison on planted faults"
timeout 330 python -u mine/teeth.py 2>&1 | cut -c1-260
date -u
echo "--- faults"
timeout 720 python -u mine/faults.py 2>&1 | cut -c1-260
date -u
