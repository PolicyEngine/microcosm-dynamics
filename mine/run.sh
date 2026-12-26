M=src/populace_dynamics/joined/abroad_paid.py; T=tests/joined/test_abroad_paid.py
python -m black --check --diff -q -l 79 $M $T | head -40; echo "black ${PIPESTATUS[0]}"
python -m ruff check --no-cache --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' --output-format concise $M $T | tail -8
timeout 200 python -m pytest -q -p no:cacheprovider --tb=short -k "not nothing_gets_lost" $T 2>&1 | tail -30
timeout 100 python mine/types_.py 2>&1 | tail -50
timeout 420 python mine/probe.py 2>&1 | tail -40
cp $M clean.txt
timeout 400 python mine/plant.py
cmp $M clean.txt && echo "clean again"
