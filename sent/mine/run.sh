T="tests/from_2024"; S="src/populace_dynamics/from_2024"
echo "--- versions"; python --version; python -c "import numpy, pandas; print(numpy.__version__, pandas.__version__)"
echo "--- lint"
black --line-length 79 --check $S $T; echo "black exit $?"
ruff check --no-cache --isolated --select E,W,F,I,B,UP --ignore E501 --line-length 79 --config 'lint.isort.known-first-party=["populace_dynamics"]' $S $T; echo "ruff exit $?"
echo "--- hashes"; sha256sum $S/*.py $T/*.py
echo "--- probe"; timeout 420 python mine/probe.py; echo "probe exit $?"
echo "--- example"; python mine/example.py; echo "example exit $?"
echo "--- faults"; timeout 600 python mine/faults.py; echo "faults exit $?"
echo "--- the fault list of the report"; timeout 480 python mine/their_faults.py; echo "exit $?"
echo "--- hashes after"; sha256sum $S/*.py
exit 0
