python -m pytest -q -p no:cacheprovider --tb=short tests/joined 2>&1 | tail -15; ls tests/joined | head -30
