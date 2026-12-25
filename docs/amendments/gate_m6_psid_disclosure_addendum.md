# gate_m6 addendum: a possible PSID overlap with gate_w1

- **ID:** `2026-12-16-m6-psid-disclosure`
- **Adds to:** `gates.gate_m6` in [`gates.yaml`](../../gates.yaml), locked as `2026-07-13-m6-gate-lock` and changed since by ratified amendments 4, 5 and 6, which its history records, the last at design commit `5b5c9c64`
- **Filed:** 2026-12-16, by the dynamics coordinator
- **Counterpart:** [gate_w1's addendum](gate_w1_psid_disclosure_addendum.md)

gate_m6 holds out interview waves of the Panel Study of Income Dynamics (PSID) from 2015 through 2023. gate_w1 holds out orderings of policy options that we derived from figures in two Urban Institute publications: Gordon Mermin's [report of December 2005](https://www.urban.org/sites/default/files/publication/51966/411260-Distributional-Effects-of-Reforming-Social-Security-through-Benefit-Reductions.PDF#page=15) and Karen Smith's [brief of October 2015](https://www.urban.org/sites/default/files/publication/72196/2015.10.16_How%20to%20make%20SS%20solvent_finalized.pdf#page=3). Data from the 2015 wave may have entered Smith's figures, and we don't know whether it did. We disclose the overlap as unresolved, under rule 17 of the [holdout registry](../design/track_b_holdout_registry.json) (entries H001 and H005).

- Smith used DYNASIM, the institute's dynamic microsimulation model, and her brief names [none of the surveys behind it](https://www.urban.org/sites/default/files/publication/72196/2015.10.16_How%20to%20make%20SS%20solvent_finalized.pdf#page=2).
- The institute's [overview of September 2015](https://www.urban.org/sites/default/files/publication/67366/2000391-The-Dynamic-Simulation-of-Income-Model-DYNASIM-%20An-Overview.pdf#page=22) says PSID data went into the model's equations for buying and selling a home, and cites a paper of 2002. A [paper of November 2017](https://crr.bc.edu/wp-content/uploads/2017/11/wp_2017-17-1.pdf#page=55) by Smith and three coauthors dates the model's equations for both to PSID data for 1984 to 2013. It doesn't say when those equations entered the model.
- PSID was [still interviewing for the 2015 wave](https://web.archive.org/web/20170519133250id_/http://psidonline.isr.umich.edu:80/data/Documentation/UserGuide2015.pdf#page=23) when Smith's brief came out, and made an [early file](https://web.archive.org/web/20160527173451id_/http://psidonline.isr.umich.edu:80/guide/misc/PSID_Annual_User_Conference_2016.pdf#page=1) of that wave available in January 2016. None of these documents says whether the model used any answers from the 2015 wave.

Mermin's report predates every wave gate_m6 holds out. Smith's brief predates all of them but 2015.

We move no threshold, cell or score of gate_m6.
