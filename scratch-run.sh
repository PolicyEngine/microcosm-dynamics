mkdir -p out-mem
/usr/bin/time -v python -m pytest tests/income_resources/test_ssi_worked_examples.py tests/income_resources/test_ssi_example_outcomes.py -q -p no:cacheprovider > out-mem/673.txt 2>&1
echo exit $?
grep -E 'passed|failed|Maximum resident|Elapsed' out-mem/673.txt
