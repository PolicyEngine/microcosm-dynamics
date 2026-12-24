S="src/populace_dynamics/from_2024"; T="tests/from_2024"; bad=0
nproc; python -c "import sys, numpy, pandas; print(sys.version.split()[0], numpy.__version__, pandas.__version__)"
sha256sum $S/*.py | cut -c1-12,65-
for part in ten chances more edges stops printed homes file; do
  echo "--- $part"
  timeout 400 python mine/main.py $part; r=$?
  [ $r = 0 ] || { echo "EXIT $r: $part"; bad=1; }
done
echo "$SECONDS s in all"
exit $bad
