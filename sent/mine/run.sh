(cd mine && timeout 400 python fuzz.py); echo "fuzz exit $?"
echo "--- better tests"; timeout 300 python mine/better_tests.py; echo "tests exit $?"
