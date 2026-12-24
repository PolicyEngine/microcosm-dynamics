sha256sum src/populace_dynamics/from_2024/widowing.py tests/from_2024/test_widowing.py
echo "--- the piece's tests"; python -m pytest tests/from_2024/test_widowing.py -q -p no:cacheprovider --tb=short; echo "pytest exit $?"
(cd mine && timeout 480 python big.py); echo "big exit $?"
echo "--- more faults"; timeout 420 python mine/mine_faults.py; echo "faults exit $?"
