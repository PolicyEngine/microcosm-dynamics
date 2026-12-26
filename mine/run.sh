T="tests/joined/test_run_calendar.py tests/joined/test_yearly_table.py"
M=src/populace_dynamics/joined
black -q --check -l 79 $M/run_calendar.py $M/yearly_table.py $T; echo "black $?"
ruff check --select E,W,F,I,B,UP --ignore E501 $M $T 2>&1 | tail -5
R=src/populace_dynamics/track_b/ret_params.py
# This copy lacks a module that another one asks for by five names alone.
test -f $R || { echo "a stand-in for ret_params.py"; printf 'from dataclasses import dataclass\n\n' > $R; for n in ParameterValue ProjectionInputs RETParameters RETYear SourcePin; do printf '\n@dataclass(frozen=True)\nclass %s:\n    pass\n' $n >> $R; done; }
for f in run_calendar yearly_table; do echo "$f"; python -m pytest -q -p no:cacheprovider --tb=short -rs --durations=6 tests/joined/test_$f.py 2>&1 | tail -40 | cut -c1-200; done
echo "the code as it was"; . mine/old_code.sh
timeout 700 python mine/faults.py
