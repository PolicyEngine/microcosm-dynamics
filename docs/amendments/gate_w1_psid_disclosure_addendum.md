# gate_w1 addendum: possible PSID overlaps with gate_m6, B2 and gate_m4

- **ID:** `2026-12-16-w1-psid-disclosure`
- **Adds to:** `gates.gate_w1` in [`gates.yaml`](../../gates.yaml), locked as `2026-07-12-w1-gate-lock` and changed since by amendments [1](gate_w1_amendment_1_family_b_di_bands.md), [2](gate_w1_amendment_2_family_a_concept_cells.md) and [3](gate_w1_amendment_3_hh_size_and_c2_pair.md)
- **Filed:** 2026-12-16, by the dynamics coordinator
- **Counterparts:** the addenda of [gate_m6](gate_m6_psid_disclosure_addendum.md), [B2](https://github.com/PolicyEngine/microcosm-dynamics/issues/42#issuecomment-7780759592) and [gate_m4](gate_m4_psid_disclosure_addendum.md)

gate_w1 holds out orderings of policy options that we derived from figures in two Urban Institute publications: Gordon Mermin's [report of December 2005](https://www.urban.org/sites/default/files/publication/51966/411260-Distributional-Effects-of-Reforming-Social-Security-through-Benefit-Reductions.PDF#page=15) and Karen Smith's [brief of October 2015](https://www.urban.org/sites/default/files/publication/72196/2015.10.16_How%20to%20make%20SS%20solvent_finalized.pdf#page=3). gate_m6, B2 and gate_m4 hold out data from the Panel Study of Income Dynamics (PSID). Some of that data may have entered the published figures, and we don't know whether it did. We disclose all three overlaps as unresolved, under rule 17 of the [holdout registry](../design/track_b_holdout_registry.json) (entries H005, H001, H002 and H004).

**gate_m6** holds out interview waves from 2015 through 2023, and **B2** holds out those of 2013 and 2015. Mermin's report came out before any of them, so only Smith's brief raises the question.

- Smith used DYNASIM, the institute's dynamic microsimulation model, and her brief names [none of the surveys behind it](https://www.urban.org/sites/default/files/publication/72196/2015.10.16_How%20to%20make%20SS%20solvent_finalized.pdf#page=2).
- The institute's [overview of September 2015](https://www.urban.org/sites/default/files/publication/67366/2000391-The-Dynamic-Simulation-of-Income-Model-DYNASIM-%20An-Overview.pdf#page=22) says PSID data went into the model's equations for buying and selling a home, and cites a paper of 2002. A [paper of November 2017](https://crr.bc.edu/wp-content/uploads/2017/11/wp_2017-17-1.pdf#page=55) by Smith and three coauthors dates the model's equations for both to PSID data for 1984 to 2013. It doesn't say when those equations entered the model.
- PSID had [released its 2013 wave](https://ccpr.ucla.edu/2015/06/02/psid-data-now-available/) by June 2015. It was [still interviewing for the 2015 wave](https://web.archive.org/web/20170519133250id_/http://psidonline.isr.umich.edu:80/data/Documentation/UserGuide2015.pdf#page=23) when Smith's brief came out, and made an [early file](https://web.archive.org/web/20160527173451id_/http://psidonline.isr.umich.edu:80/guide/misc/PSID_Annual_User_Conference_2016.pdf#page=1) of that wave available in January 2016. None of these documents says whether the model used any answers from the 2015 wave.

**gate_m4** holds out employment status from interview waves between 1982 and 2023. Both publications raise the question.

- Mermin credits the figures gate_w1 uses to the [Congressional Budget Office](https://www.urban.org/sites/default/files/publication/51966/411260-Distributional-Effects-of-Reforming-Social-Security-through-Benefit-Reductions.PDF#page=7) and doesn't say what data the office used.
- The DYNASIM overview lists PSID data for 1980 to 2007 among the sources for [labor supply and earnings](https://www.urban.org/sites/default/files/publication/67366/2000391-The-Dynamic-Simulation-of-Income-Model-DYNASIM-%20An-Overview.pdf#page=17). It doesn't say whether the model used the employment-status answer gate_m4 holds out.

Both gates also hold tables from the Social Security Administration's 2023 disability report, and the registry already lists them against each other.

We move no threshold, cell or score of gate_w1.
