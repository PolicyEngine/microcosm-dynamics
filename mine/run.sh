D=src/populace_dynamics/from_2024
T=tests/from_2024
for f in $(find src tests -name "*.py" -o -name "*.json" | sort); do [ -f old/$f ] && { cmp -s $f old/$f || echo "differs: $f"; }; done
sha256sum $D/*.py | cut -c1-16,65- 
black -q --check -l 79 $D/columns.py $T/*.py; echo "black $?"
ruff check --select E,W,F,I,B,UP --ignore E501 $D/columns.py $T | tail -5
for f in $T/test_*.py; do echo "$(basename $f) $(python -m pytest -q -p no:cacheprovider --tb=line $f 2>&1 | tail -1)"; done
python -c "import os, populace_dynamics as p; print(os.path.relpath(p.__file__))"
timeout 800 python mine/faults.py
