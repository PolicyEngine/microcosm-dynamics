M=src/populace_dynamics/joined/abroad_paid.py; T=tests/joined/test_abroad_paid.py
python -m black --version | head -1
python -m black --check --diff -q -l 79 $M $T | head -60; echo "black ${PIPESTATUS[0]}"
python -m ruff check --no-cache --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' --output-format concise $M $T | tail -15
python -m pytest -q -p no:cacheprovider --tb=short --durations=5 $T > t.log 2>&1; tail -c 9000 t.log
PYTHONPATH=$PYTHONPATH:$PWD python mine/sweep.py
