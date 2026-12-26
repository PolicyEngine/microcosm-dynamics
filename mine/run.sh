export PYTHONPATH=$PWD/src:$PWD
M=src/populace_dynamics/open_population/living_marriages.py; S=tests/open_population/test_stream_injection.py
P="python -m pytest -q -vv -p no:cacheprovider -p no:warnings --tb=short"
K="excludes_exactly or only_the_known_registry or every_stream_reader_is"
echo "--- sweep"; timeout 200 python mine/sweep.py 2>&1 | tail -3 | cut -c1-500
$P $S -k "$K" > mine/with.txt 2>&1; mv $M mine/kept.txt; $P $S -k "$K" > mine/without.txt 2>&1; mv mine/kept.txt $M
for f in with without; do tail -1 mine/$f.txt; grep -v ' in [0-9.]*s' mine/$f.txt | sha256sum; echo "named: $(grep -c 'living_marriages\|marital_merge\|yearly_table' mine/$f.txt)"; done
