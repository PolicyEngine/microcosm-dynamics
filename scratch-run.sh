export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
F="src/populace_dynamics/baselines/base.py tests/baselines/test_age_footing.py"
black --version | head -1; black --check -q --line-length 79 $F && echo "black fine" || { black -q --line-length 79 --diff $F | head -40; }
ruff check $F && echo "ruff fine"
python -m pytest -q -p no:cacheprovider tests/baselines tests/mortality_ses 2>&1 | tail -12
python mine/faults.py
python - <<'PY'
import json
from populace_dynamics.baselines import TR2026Intermediate, CBO2026LongTerm
for f in (TR2026Intermediate, CBO2026LongTerm):
    b = f(); m = b.population_mortality(range(2030, 2031))
    for sex in ("female", "male"):
        e = b.qx(2030)[sex]; c = m.qx_by_year[2030][sex]
        print(f.__name__, sex, " ".join(f"{a}:{100 * (e[a] / c[a] - 1):.2f}%" for a in (20, 40, 65, 70, 75, 80, 85, 90, 95, 100, 105, 110, 115, 119)))
PY
