# Which planted faults do the two test files notice? Ids and words only.
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
T=tests/group_breakdowns
python faults/plant.py /tmp/words.tsv --faults=faults/part-2.json tables=$T/test_compared_tables.py groups=$T/test_source_groups.py 2>/dev/null
code=$?
echo "seconds $SECONDS, exit $code"
exit $code
