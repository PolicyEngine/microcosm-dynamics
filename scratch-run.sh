python - <<'EOF_KEEP' || exit 99
import json, os, shutil, subprocess
told = json.load(open("mine/told.json"))
for sha, paths in told["old"].items():
    subprocess.run(["git", "fetch", "-q", "--depth", "1", "origin", sha], check=True)
    for path in paths:
        found = subprocess.run(["git", "show", f"FETCH_HEAD:{path}"], capture_output=True)
        if found.returncode == 0:
            os.makedirs(os.path.dirname("old/" + path), exist_ok=True); open("old/" + path, "wb").write(found.stdout)
keep = set(told["keep"])
every = [p for p in subprocess.run(["git", "ls-files", "-z"], capture_output=True, text=True, check=True).stdout.split("\0") if p]
gone = [p for p in every if p not in keep and not p.startswith("mine/")]
for p in gone: os.remove(p)
shutil.rmtree(".git")
print(len(every) - len(gone), "files kept,", len(gone), "removed")
EOF_KEEP
export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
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
