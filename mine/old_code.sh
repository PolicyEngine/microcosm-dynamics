# The final tests on the code as it was: each repair needs a test that fails.
mkdir -p before; cp -r src tests before/; test -d data && cp -r data before/
for f in run_calendar yearly_table; do cp old/$M/$f.py before/$M/$f.py; done
(cd before && PYTHONPATH=$PWD/src python -m pytest -q -p no:cacheprovider --tb=no -rfE $T > ../before.txt 2>&1)
tail -1 before.txt
grep "^FAILED" before.txt | sed 's/.*:://; s/[[ ].*//' | sort | uniq -c
rm -r before
