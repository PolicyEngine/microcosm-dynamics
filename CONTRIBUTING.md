# Contributing to Microcosm Dynamics

You can help whether you write code or know Social Security's rules.

## What helps most

If the model departs from the law, tell us in an [issue](https://github.com/PolicyEngine/microcosm-dynamics/issues). Give the case you tried, the result you got and the statute, regulation or section of the Social Security Administration's operations manual (POMS) that says otherwise. You can also turn one of the agency's worked examples into a test, or point us to a published table or study to compare the model with.

To find something to build, read the next steps in the [parity ledger](docs/parity-ledger.md). Some depend on others and the ledger can trail the code, so tell us in an issue which one you'd like to take.

## Set up and test

Fork the repository and clone your fork with its full history, which one of our tests looks up. In a virtual environment with Python 3.10 to 3.14 (GitHub runs the full suite on 3.14), run:

```bash
make install      # package and development tools
pytest tests/ss   # tests of the benefit rules
make test         # full test suite
make format       # Black
```

Pytest skips the tests that need survey files or a `policyengine-us` checkout.

We write the [documentation](https://policyengine.github.io/microcosm-dynamics/) as a Quarto book in `docs/`. With Quarto 1.9 or later, `make docs` builds it and `make docs-serve` serves it at http://localhost:3004.

## Send a pull request

Open your pull request against `master`, say what you changed and why, and if the change touches code, add a test that fails without it. `make format` covers the whole repository, so commit only the files you meant to change. GitHub tests each pull request, and every check has to pass before we merge.

Before anyone scores a new component, we post on [issue #42](https://github.com/PolicyEngine/microcosm-dynamics/issues/42) which statistics we'll compare and how close counts as a pass. Suggest both in your pull request, and wait for our post before you score yours.

## Questions

Open an issue, or write to Max Ghenis at max@policyengine.org. We welcome everyone, and ask you to keep disagreements respectful and about the work.
