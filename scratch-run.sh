#!/bin/bash
# The settings of the last comparison again, in moderate slices, on the present facts of both ways.
set -u
export PYTHONDONTWRITEBYTECODE=1
D=two_methods; END=$(( $(date +%s) + 3150 ))
run() { left=$(( END - $(date +%s) )); [ $left -gt 20 ] || { echo "no time for $*"; return; }; ONLY=${O:-} python -B $D/compare_run.py --seconds=$left "$@" 2>&1 | tail -3; }
run control 1990
run drawn 1970 1976 1977 1978 1983 1984 1986 1987 1988 1991 1994 1995 2014 2020
run years 1970 1976 1977 1978 1983 1986 1987 1991 1994 1995 2014 2020
run rights 1970 1987 1995 2020
run complete 1977 1987 2020
run random $(seq 1968 2026)
O=business,private_person,federal,state_local,nonprofit_501c3,other_exempt KEEP=0.01 run clashes 1977 1987 2020
run variants 1975 1987
O=00,01,02,03,04,05,07,08,09,10,11,16,24 run newyears 1970 1987 2020
SMALL=1 SAMPLE=6 run singles 1970 1987 2020
SMALL=1 SAMPLE=4 run newsingles 1970 1977 1987 1995 2020
run unknowns 1983 1988 1991 1996
run complete 1970 1994
run drawn 1968 1975 1985 1989 1992 1996 2018 2024
SAMPLE=3 run pairs 1977 1987
tar czf results.tgz -C $D compare-results-3
ls $D/compare-results-3 | wc -l
