mkdir -p mine/tmp && export TMPDIR=$PWD/mine/tmp
cd mine && PYTHONPATH=../src:. timeout 1000 python again.py old/scripts ../scripts ../tests 667 1266 1 2>&1 | cut -c1-600 | tail -150
echo "exit ${PIPESTATUS[0]}"
