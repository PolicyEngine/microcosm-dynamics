export PYTHONPATH=$PWD/src:$PWD
M=src/populace_dynamics/open_population/coming_of_age.py; T=tests/open_population/test_coming_of_age.py
P="python -B -m pytest -q -p no:cacheprovider --tb=short"
echo "-- the piece"; $P $T --durations=4 2>&1 | tail -50 | cut -c1-200
echo "-- the neighbor with two failures"; $P tests/open_population/test_stream_injection.py --tb=line 2>&1 | tail -12 | cut -c1-500
F="$M $T src/populace_dynamics/joined/yearly_table.py tests/joined/test_yearly_table.py"
echo "-- Black"; python -m black -q --diff -l 79 $F | grep '^[+-]' | head -60
echo "-- Ruff"; python -m ruff check --no-cache --output-format concise --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' $F | tail -15
echo "-- faults"; timeout 900 python -B mine/faults.py 2>&1 | cut -c1-520
echo "-- without the module, the group and the test"; rm $M $T
python - <<'X'
import re
from pathlib import Path
p = Path("src/populace_dynamics/joined/yearly_table.py"); s = p.read_text()
p.write_text(re.sub(r'    "admitted": \{.*?\n    \},\n', "", s, flags=re.S)); print(len(s) - len(p.read_text()), "characters out")
X
$P tests/open_population/test_stream_injection.py --tb=line 2>&1 | tail -4 | cut -c1-300
