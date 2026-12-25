set -uo pipefail
python scripts/track_b_exposure_inventory.py --check; echo "data list: $?"
F="scripts/track_b_exposure_inventory.py src/populace_dynamics/data/family_accuracy.py tests/data/test_family_accuracy.py"
ruff check $F; echo "ruff: $?"
black --check $F; echo "black: $?"
python -m pytest -q -p no:cacheprovider --tb=short tests/data/test_family_accuracy.py tests/test_track_b_exposure_inventory.py; echo "tests: $?"
