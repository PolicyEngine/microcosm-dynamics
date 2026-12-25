mkdir -p out-mem
/usr/bin/time -v python -m pytest tests/data/test_family_accuracy.py -q -p no:cacheprovider > out-mem/692.txt 2>&1
echo exit $?
grep -E 'passed|failed|Maximum resident|Elapsed' out-mem/692.txt
