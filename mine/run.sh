export PYTHONPATH=$PWD/src:$PWD
F="src/populace_dynamics/joined/year_store.py src/populace_dynamics/open_population/harness.py tests/joined/test_year_store.py tests/open_population/test_stream_injection.py"
python -m black -q --diff -l 79 $F | head -30
python -m ruff check --no-cache --output-format concise --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' $F | tail -5
python -B mine/left.py 2>&1 | cut -c1-200 | head -40
timeout 300 python -B mine/faults.py
(ls tests/joined/test_year_store.py tests/joined/test_*.py; ls tests/open_population/test_*.py tests/test_aligned_run.py mine/test_probe.py) | sort -u | timeout 700 xargs -P 4 -I{} sh -c 'python -B -m pytest -q -p no:cacheprovider --tb=line -W ignore {} > /tmp/$(basename {}).txt 2>&1; echo "{}: $(tail -1 /tmp/$(basename {}).txt)"'
grep -hE "^(FAILED|ERROR)" /tmp/test_*.txt | cut -c1-200
