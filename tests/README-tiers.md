# Pytest test tiers

Collection assigns every test exactly one tier marker by statically reading
its module source through `item.fspath`. It does not import any test module
beyond pytest's normal collection. Classification uses this precedence:

1. `reproduction_legacy`: `tests/test_gate2_candidate*.py`, the frozen
   historical reproduction ledger.
2. `oracle_policyengine`: modules that reference
   `POPULACE_DYNAMICS_PE_US_DIR`, `POPULACE_DYNAMICS_PE_US_PYTHON` (the
   interpreter with policyengine-us installed) or the legacy default
   `~/PolicyEngine/policyengine-us` checkout.
3. `artifact`: the path-exact, design-sanctioned M6 truth-side byte-identity
   test (`test_m6_truth_identity.py`). It reads staged PSID when available,
   never runs a projection, and skips cleanly when the data are absent.
4. `integration_psid`: all other modules that reference
   `POPULACE_DYNAMICS_PSID_DIR` or the default `~/PolicyEngine/psid-data`
   root.
5. `artifact`: modules that read committed `runs/*.json` evidence artifacts,
   reference committed `data/external` evidence, or import one of the
   entry-11 source/registry modules that reads those bytes transitively.
6. `unit`: all remaining tests.

`tier_counts.json` holds each test module's tier and its number of tests, one
line for each module. A full-suite collection checks it. When you add, move or
drop tests, run this from the repository root and commit the file:

```sh
python scripts/count_test_tiers.py
```

Two branches that change different modules change different lines, so they
usually merge without a recount. If the lines are neighbors, Git reports a
conflict: take either side, run the script again and commit what it writes.

## Totals and one tier at a time

```sh
python scripts/count_test_tiers.py --totals
pytest --collect-only -q -m unit | tail -1
pytest -m unit
```
