# Microcosm Dynamics

The nonprofit PolicyEngine builds Microcosm Dynamics, an open-source dynamic microsimulation model of the United States, centered on Social Security. Each year, people in the full model can work, marry, have children, become disabled, claim benefits or die, and the model applies Social Security's rules to each life. Researchers use such models for questions one year's data can't answer, like which retirees a benefit cut affects decades from now.

## What it can do today

We draw the model's people from the Panel Study of Income Dynamics (PSID), a University of Michigan survey that has followed American families since 1968. The model can project people born in 1980 or earlier from 2010 to 2030 and report how a reform changes average benefits by age group. These projections use the Social Security Trustees' 2008 assumptions and only part of the model: after 2010, nobody earns, marries, divorces or has children, and no immigrants arrive. In our main results nobody claims earlier or later because of a reform, and we don't check whether people worked long enough to qualify.

The model can also apply a reform to incomes people reported to the survey, to show how poverty changes at age 67 or who receives a new minimum benefit. The reforms we've run include a smaller cost-of-living adjustment and a full retirement age rising to 68, both from 2010, and a 13 percent benefit cut and a minimum benefit, both from 2004.

The model can't yet estimate a national cost, Social Security's 75-year balance or the year its trust funds run out. We built it to start from Microcosm, PolicyEngine's national population dataset, but so far no projection does.

## How we test it

We test the model one component at a time, and our results for the four reforms above, projections included, use no component that has passed. Before we score a component, we register in public which statistics we'll compare and how close counts as a pass. We score each registered version once, against outside sources or data we didn't fit it to, and publish every result. We call these tests gates, keep the terms in [`gates.yaml`](gates.yaml) and post registrations and results on [issue #42](https://github.com/PolicyEngine/microcosm-dynamics/issues/42).

Our model of work-limiting disability passed on the first try, and our model of household composition passed after earlier versions failed. Our models of earnings histories, marriage and births, and the full engine, which runs every yearly step, passed only after we changed the terms in public. For earnings histories, the version that passed had failed under the old terms. The engine passed against the PSID's records of marriages, disability and earnings for 2015 to 2019, which we had seen when we chose parts of its design and of the gate. Its earnings model failed a second gate, for 2010 to 2014. We have no gate for deaths, claiming ages or disability insurance awards. So we can't say yet that the model reproduces older people's work, benefits and widowhood. In most gates we score against the PSID, so we don't yet know how far the survey differs from the population.

We've published four registered comparisons with DYNASIM3, the previous generation of the Urban Institute's model, one for each reform above. Three rely on our rules for filling gaps in recorded careers, which failed their gate. We can't tell which model comes closer to the truth, so we report each difference without grading it, in our [paper](https://microcosm.institute/dynamics/paper) and [scorecard](https://microcosm.institute/dynamics/scorecard).

We also ran 10,800 made-up families through our benefit rules and the Social Security Administration's calculator, and [published](https://github.com/PolicyEngine/microcosm-dynamics-measurements) the rules behind the differences, an example of each and the cases we can't explain.

## Run it on your computer

With Python 3.10 to 3.14, run:

```bash
git clone https://github.com/PolicyEngine/microcosm-dynamics.git
cd microcosm-dynamics
python3 -m venv .venv
source .venv/bin/activate
make install
make test   # over an hour of computing on GitHub
```

Pytest skips the tests that need survey files. Our projections and comparisons need the PSID's files, free from its website, in `~/PolicyEngine/psid-data`.

In `src/populace_dynamics/` (the project's earlier name), `engine/` runs the yearly projection, `harness/` scores components and `ss/` computes benefits, with parameters from `policyengine-us`, which you clone separately. We run gates and comparisons from `scripts/` and commit results to `runs/`.

## Take part

Open an issue, or follow [CONTRIBUTING.md](CONTRIBUTING.md) and send a pull request. To find something to build, read the [parity ledger](docs/parity-ledger.md), which sets our model beside DYNASIM point by point, and ask us first, because the ledger can trail the code. With questions, write to Max Ghenis at max@policyengine.org.

## License

We publish the code, estimates and tests under the [MIT license](LICENSE).
