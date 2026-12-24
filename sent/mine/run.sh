sha256sum src/populace_dynamics/from_2024/*.py | cut -c1-16,65-
timeout 1100 python mine/main.py 3000 3000 1500 > all.txt 2>&1; code=$?
cut -c1-420 all.txt
echo "exit $code, $SECONDS s"
exit $code
