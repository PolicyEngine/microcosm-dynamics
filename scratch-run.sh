set -uo pipefail
python scripts/track_b_exposure_inventory.py; echo "list written: $?"
git status --short
git diff --stat
python scripts/track_b_exposure_inventory.py --check; echo "check: $?"
ruff check scripts/track_b_exposure_inventory.py src/populace_dynamics/data/family_accuracy.py tests/data/test_family_accuracy.py; echo "ruff: $?"
black --check scripts/track_b_exposure_inventory.py src/populace_dynamics/data/family_accuracy.py tests/data/test_family_accuracy.py; echo "black: $?"
git add -A; git commit -q -m 'With the list'
python -m pytest -q -p no:cacheprovider --tb=short tests/data/test_family_accuracy.py tests/test_track_b_exposure_inventory.py; echo "tests: $?"
