export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
python mine/plant.py mine/cases2.py | cut -c1-230
export PYTHONPATH=$PWD/src:$PWD
python - <<'END'
import pathlib, runpy
given = runpy.run_path("mine/cases.py")
file = pathlib.Path(given["FILE"]); text = file.read_text()
for old, new in given["QX"]:
    assert text.count(old) == 1
    text = text.replace(old, new)
file.write_text(text)
END
echo "== with the comparison at an exact age"
python -m pytest -q --tb=short -p no:cacheprovider mine/test_other_way.py 2>&1 | tail -4
