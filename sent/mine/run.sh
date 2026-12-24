set -u
stamp() { echo "== $1 at $SECONDS s"; }
cp mine/conftest_shim.py tests/conftest.py
export PYTHONPATH="$PWD/src:$PWD/scripts"
python -c "import sys, pandas, numpy, importlib.util as u; print(sys.version.split()[0], 'pandas', pandas.__version__, 'numpy', numpy.__version__, 'h5py', bool(u.find_spec('h5py')))"
stamp "the new tests"
timeout 400 python -m pytest tests/test_joined_run_loop.py -q -p no:cacheprovider --tb=short -rs --durations=8 2>&1 | tail -90
stamp "seeds"
timeout 200 python mine/survey.py 30
stamp "faults"
timeout 600 python mine/faults.py
rm tests/conftest.py
stamp "older tests that read the folder"
timeout 200 python -m pytest tests/test_joined_run_invented.py -q -p no:cacheprovider --tb=short -k "readme or import or data_file or book" 2>&1 | tail -15
stamp "end"
