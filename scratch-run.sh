#!/bin/bash
# Two ways to answer the same invented workers, compared. The first runs its own checks too.
set -u
export PYTHONDONTWRITEBYTECODE=1
D=two_methods; END=$(( $(date +%s) + 3050 ))
( time timeout 3000 python3 -I $D/second_method.py ) > self-full.txt 2>&1 &
( time timeout 900 python3 -I $D/second_method.py --short ) > self-short.txt 2>&1 &
run() { left=$(( END - $(date +%s) )); [ $left -gt 20 ] || { echo "no time for $*"; return; }; ONLY=${O:-} python -B $D/compare_run.py --seconds=$left "$@" 2>&1 | tail -4; }
Y="1968 1969 1970 1971 1972 1973 1974 1975 1976 1977 1978 1979 1980 1981 1982 1983"
run days $Y
run visas 1968 1975 1981 1982 1983 1986 1987 1988 1989 1990 1991 1992 1993 1994 1995 1998 2005 2020
O=17 run newyears $Y 1984
O=18 run newyears 1968 1970 1975 1976 1977 1978 1979 1983 1984 2000 2020
O=19 run newyears 1970 1977 1983 1984 1988 2020
O=21 run newyears 1970 1985 1986 1987 1988 1989 2020
O=22 run newyears 1968 1971 1972 1975 1976 1977 1980 1984 1985 1986 1987 1988 1989 1994 1995 1996 2020
O=23 run newyears 1983 1984 1985 1986 1987 1988 1989 1990 1991 2020
O=20 run newyears 1993 1994 1995 2020
run marks 1970 1975 1977 1978 1983 1984 1986 1988 1989 1990 1993 1994 1995 2000 2020
run quarters 1968 1972 1976 1977 1978 1983 1984 2020
run own 1970 1975 1977 1978 1982 1986 1987 1991 1994 1995 2014 2020
O=06,08,12,13,14,15 run newyears 1977 1995 2020
run unknowns 1970 1977 1986 1987 1994 1995 2014 2020
run newrandom 1970 1976 1977 1978 1983 1984 1986 1988 1994 1995 2020
O=11,16,09,10 run newyears 1977 1991 2020
run own 1972 1976 1983 1984 1988 1990 1996 2000
wait
tar czf results.tgz -C $D compare-results-3
ls $D/compare-results-3 | wc -l; tail -5 self-short.txt self-full.txt
