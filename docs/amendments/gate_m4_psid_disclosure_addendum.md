# gate_m4 addendum: a possible PSID overlap with gate_w1

- **ID:** `2026-12-16-m4-psid-disclosure`
- **Adds to:** `gates.gate_m4` in [`gates.yaml`](../../gates.yaml), locked as `2026-07-12-m4-gate-lock`
- **Filed:** 2026-12-16, by the dynamics coordinator
- **Counterpart:** [gate_w1's addendum](gate_w1_psid_disclosure_addendum.md)

gate_m4 holds out employment status from Panel Study of Income Dynamics (PSID) interview waves between 1982 and 2023. gate_w1 holds out orderings of policy options that we derived from figures in two Urban Institute publications: Gordon Mermin's [report of December 2005](https://www.urban.org/sites/default/files/publication/51966/411260-Distributional-Effects-of-Reforming-Social-Security-through-Benefit-Reductions.PDF#page=15) and Karen Smith's [brief of October 2015](https://www.urban.org/sites/default/files/publication/72196/2015.10.16_How%20to%20make%20SS%20solvent_finalized.pdf#page=3). The answers gate_m4 holds out may have entered those figures, and we don't know whether they did. We disclose the overlap as unresolved, under rule 17 of the [holdout registry](../design/track_b_holdout_registry.json) (entries H004 and H005).

- Mermin credits the figures gate_w1 uses to the [Congressional Budget Office](https://www.urban.org/sites/default/files/publication/51966/411260-Distributional-Effects-of-Reforming-Social-Security-through-Benefit-Reductions.PDF#page=7) and doesn't say what data the office used.
- Smith used DYNASIM, the institute's dynamic microsimulation model, and her brief names [none of the surveys behind it](https://www.urban.org/sites/default/files/publication/72196/2015.10.16_How%20to%20make%20SS%20solvent_finalized.pdf#page=2). The institute's [overview of September 2015](https://www.urban.org/sites/default/files/publication/67366/2000391-The-Dynamic-Simulation-of-Income-Model-DYNASIM-%20An-Overview.pdf#page=17) lists PSID data for 1980 to 2007 among the sources for labor supply and earnings. It doesn't say whether the model used the employment-status answer gate_m4 holds out.

Both gates also hold tables from the Social Security Administration's 2023 disability report, and the registry already lists them against each other.

We move no threshold, cell or score of gate_m4.
