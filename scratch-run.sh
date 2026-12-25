mkdir -p out-mem
/usr/bin/time -v python -m pytest tests/income_resources/test_psid_yearly_labor_income.py tests/income_resources/test_psid_yearly_labor_income_metadata.py tests/income_resources/test_psid_yearly_labor_income_properties.py tests/income_resources/test_psid_yearly_labor_income_table.py -q -p no:cacheprovider > out-mem/693.txt 2>&1
echo exit $?
grep -E 'passed|failed|Maximum resident|Elapsed' out-mem/693.txt
