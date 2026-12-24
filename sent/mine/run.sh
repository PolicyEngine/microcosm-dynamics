date -u
timeout 400 python mine/compare.py 30000 6000 270 > compare.txt 2>&1 &
timeout 420 python -u mine/faults.py earlier > earlier.txt 2>&1 &
wait
echo "--- drawn books, with parents in either order, more small children, and amounts one by one"
tail -32 compare.txt | cut -c1-500
echo "--- faults that no test catches: a family for each"
timeout 60 python mine/survivors.py 2>&1 | tail -8 | cut -c1-300
echo "--- a look before the window"
timeout 120 python mine/earlier_cases.py 2>&1 | tail -8 | cut -c1-300
cut -c1-300 earlier.txt | tail -4
date -u
echo "--- the comparison on planted faults"
timeout 420 python -u mine/teeth.py 2>&1 | cut -c1-260
date -u
