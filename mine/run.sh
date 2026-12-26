cp mine/support.py tests/track_b_gross_benefit_support.py; touch tests/__init__.py
cp mine/ret_params.py src/populace_dynamics/track_b/ret_params.py
for t in tests/test_benefit_rules.py tests/test_old_benefit_rules.py; do python -m pytest -q --tb=short -p no:cacheprovider -k "not no_new_user and not has_an_argument" $t | tail -12 | cut -c1-200; done
python mine/cases.py
python mine/faults.py
