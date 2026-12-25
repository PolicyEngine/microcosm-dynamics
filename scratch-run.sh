#!/bin/bash
# Small changes, one at a time in a copy, and what the tests say of each.
export PYTHONDONTWRITEBYTECODE=1
python scratch_checks/planted2.py run > planted2.txt 2>&1
tail -3 planted2.txt
