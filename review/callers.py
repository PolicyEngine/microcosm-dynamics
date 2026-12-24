"""What the three other programs get from the measures, with either version."""



from populace_dynamics.cohorts import age67, psid2010
from populace_dynamics.estimates import lifetime_measures as lm
from populace_dynamics.group_breakdowns import common, min_benefit, uniform_cut
from populace_dynamics.uniform_cut_track_u import runner
from tests.estimates import test_lifetime_measures as t
from tests.group_breakdowns.test_compared_run import INPUT_SEED, projection


def show(name, frame, record):
    text = frame.astype(str).to_csv() + repr(record)
    print(name, lm._sha256(text.encode())[:16], len(frame))


def main():
    data, raws = projection.build_invented_inputs(INPUT_SEED)
    rates, interest = t._rates(), t._interest()
    cut = runner.invented.invented_age67_inputs(
        seed=INPUT_SEED, supplement_waves_staged=True
    )
    members = age67.build_age67_cohort(cut, age67.Age67Spec()).observations
    for policy in lm.MissingSpousePolicy:
        for divisor in lm.AverageDivisor:
            supplied = uniform_cut.LifetimeInputs(
                data.params,
                rates,
                interest,
                lm.ReportEarningsConventions(
                    divisor=divisor, missing_spouse=policy
                ),
            )
            show(
                f"uniform cut, {policy.value}, {divisor.value}",
                *uniform_cut.lifetime_frame(members, cut, supplied),
            )

    def episodes(wave):
        history = raws[wave].marriage_history
        rows = psid2010._episodes_with_separation(history)
        return rows, tuple(sorted(set(history.person_id)))

    for cohort in (data.cohort, *data.additional_cohorts):
        options = common.LifetimeOptions(rates, interest, episodes)
        show(
            f"both projections, wave {cohort.anchor_wave}",
            *common._lifetime_side(cohort, data.params, options),
        )
    # The call in the minimum-benefit program, on the same invented people.
    rows, ids = episodes(2011)
    careers = raws[2011].observed_earnings.rename(columns={"period": "year"})
    result = min_benefit.g2.lifetime_payroll_tax_pv_at_62(
        careers[["person_id", "year", "earnings"]],
        data.cohort.persons[["person_id", "birth_year"]],
        data.params,
        shared=True,
        rates=rates,
        interest=interest,
        marriage_episodes=rows,
        separated_is_married=True,
        marriage_history_person_ids=ids,
    )
    show("minimum benefit", result.frame, result.provenance)


main()
