A=src/populace_dynamics/award_share_score.py
E=src/populace_dynamics/harness/career_change_score.py
G=src/populace_dynamics/open_population/gate_scoring.py
TA=tests/test_award_share_score.py
TE=tests/harness/test_career_change_score.py
TG=tests/open_population/test_gate_scoring.py
black -q --check -l 79 $A $E $G $TA $TE $TG; echo "black $?"
black -q --diff -l 79 $TA $TE $TG $E | grep '^[+-]' | head -30
ruff check --no-cache --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' $A $E $G $TA $TE $TG 2>&1 | tail -5
P="python -m pytest -q -p no:cacheprovider"
for t in $TE $TA tests/income_resources/test_rank_ageing.py $TG; do
  echo "== $t"; $P --tb=short $t > full.txt 2>&1; tail -1 full.txt; grep -E '^(FAILED|E  )' full.txt | cut -c1-200 | head -12
done
echo "== probes"
timeout 400 $P -rP --tb=short mine/probes.py > probes.txt 2>&1; grep -vE '^(=|_| *$|-)' probes.txt | cut -c1-170 | tail -60
echo "== new index test without the new refusal"
cp $E keep.py; sed -i 's/if _is_flag(year):/if False:/' $E
$P --tb=no -rf $TE -k "no_year_of_the_index" 2>&1 | tail -4 | cut -c1-150; cp keep.py $E
echo "== faults"
timeout 600 python mine/plant.py; echo "faults end $?"
