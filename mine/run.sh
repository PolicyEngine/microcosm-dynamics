python --version; ls; python mine/look.py 2>&1 | tail -60
python -m pytest -q -x tests/test_projected_deaths_check.py tests/test_disabled_worker_deaths_check.py 2>&1 | tail -15
