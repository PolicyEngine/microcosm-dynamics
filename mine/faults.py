"""Plant one fault at a time as Python loads the file, and name the tests that fail."""
import contextlib, io, sys
from importlib.machinery import SourceFileLoader
import pytest
M, S = "joined/pay_start_2024.py", "scripts/fit_pay_law_2024.py"
F = [
 (M, "_wage", "isinstance(wage, (bool, np.timedelta64)) or ", "", "a_wage_is"),
 (M, "_over_index", "pay / wages_of(years, index)", "pay / wages_of(years, index).iloc[0]", "takes_each_years or reference_group_has"),
 (M, "_means", '["value"].mean()', '["value"].median()', "takes_each_years or reference_group_has"),
 (M, "reference_group", "groupby(people).last()", "groupby(people).first()", "reference_group_has"),
 (M, "_panel_rows", "na_value=np.nan)", "na_value=0.0)", "panel_of_other"),
 (M, "_ranks", "ranks = (below + with_equals) / 2 / up_to[-1]", "ranks = below / up_to[-1]", "rank_by_hand"),
 (M, "law_state", ").between(AGE_MIN, AGE_MAX)\n    rows", ").between(AGE_MIN, LAST_AGE)\n    rows", "takes_each_years"),
 (M, "generator_for", 'people.loc[before, "pay_2022"].tolist()', 'people.loc[before, "pay_2024"].tolist()', "ada_in_2024 or fitted_law"),
 (M, "_stop", 'out.loc[stops & even, "gen_earn_w2"]', 'out.loc[stops, "gen_earn_w2"]', "ada_by_hand and recovery"),
 (M, "_runs", '(roster["di_entitled"] | converted)', 'roster["di_entitled"]', "as_long"),
 (M, "pay_after_award: end", "ran = _runs(roster) | _known(recovery == year)", "ran = _runs(roster) | _known(recovery >= award)", "as_long"),
 (M, "pay_after_award: touched", "& _known(recovery == year - 1)", "& _known(recovery < year)", "whose_pay"),
 (M, "pay_after_award: same year", "        & ~_known(award == recovery)\n", "", "recovery_in_the_year"),
 (M, "pay_after_award: 0 followed", '(roster["gen_earn_w4"] > 0)', '(roster["gen_earn_w4"] >= 0)', "whose_pay"),
 (M, "pay_after_claim", '_known(since < roster["di_award_year"])', '_known(since <= roster["di_award_year"])', "later_award"),
 (M, "check_memory: 2027", "elif year < START + 4:", "elif year < START + 3:", "memory_that"),
 (M, "check_memory: odd", "((pay != 0) | (year % 2 == 0))", "(year % 2 == 0)", "memory_that"),
 (M, "wages_of", "(np.isfinite(wages) & (wages > 0))", "(np.isfinite(wages) & (wages >= 0))", "a_wage_is"),
 (M, "with_memory", '    out["earnings"] = roster["earnings"]\n', "", "inside_or_left_out"),
 (M, "pay_after_award: 2024", "(year > START and year % 2 == 0)", "(year % 2 == 0)", "nobodys"),
 (M, "_check_awards: older", "(award.isna().to_numpy() | older)", "award.isna().to_numpy()", "unknown_year"),
 (M, "pay_after_claim: file", '.mask(old, START)', '', "later_award"),
 (M, "_year_of", "(year != year.max()) | (year < START)", "(year < START)", "memory_that"),
 (S, "fit_pay_law", "age_lead=0", "age_lead=1", "never_sees"),
 (S, "made_up_panel", "level * wage, 0.0", "level * wages.iloc[-1], 0.0", "panel_needs"),
 (M, "_check_awards: older", "older = _runs(roster) & _known(recovery > award)", "older = _known(recovery > award)", "as_long"),
 (M, "pay_after_claim: unknown award", "_known(since <= START)", "_known(since < START)", "old_claim_beside"),
 (M, "pay_after_claim: this year", 'late = _known(roster["claim_year"] >= year)', 'late = _known(roster["claim_year"] > year)', "year_of_a_claim"),
 (M, "pay_after_award: award year", "stopped = _stop(roster, _known(award < year) & ran, rule)", "stopped = _stop(roster, _known(award <= year) & ran, rule)", "as_long"),
 (M, "check_memory: from 2028", 'known.append("gen_earn_w4")', "pass", "memory_that"),
 (M, "_stop: before", "people = roster.loc[stops, names]", "people = roster.assign(earnings=roster['gen_earn_w4']).loc[stops, names]", "people_whom_a_rule"),
 (S, "made_up_panel: ages", "(age <= LAST_AGE)]", "(age < LAST_AGE)]", "seed_of_the_fit"),
 (M, "wages_of: whole years", "_wage(index, year) for year", "_wage(index, int(year)) for year", "whole_year"),
 (M, "_stop: 2024", 'stops &= (roster["year"] > START).to_numpy()', 'stops &= (roster["year"] >= START).to_numpy()', "nobodys"),
 (M, "_means: order", 'rows = rows.sort_values(["person", "year"])', "rows = rows.copy()", "shuffled"),
 (M, "law_state: known 0", 'known = past_pay[labor.notna() &', 'known = past_pay[(labor > 0) &', "inside_or_left_out"),
 (M, "_check_awards: ahead", '_known(roster[name] > year) for name', '_known(roster[name] > year + 1) for name', "disability_year"),
 (M, "pay_after_claim: no check", "    _check_awards(roster, year, _runs(roster) & unclear)\n", "", "old_claim_beside or disability_year"),
 (M, "pay_after_claim: a list", "    except TypeError as error:\n", "    except ZeroDivisionError as error:\n", "wrong_words"),
 (M, "pay_after_claim: before the repair", "(again & _known(since < year))", "(again & ~again)", "began_again"),
 (M, "pay_after_claim: again", '_known(roster["di_recovery_year"] > START)', '_known(roster["di_recovery_year"] >= START)', "began_again"),
 (M, "pay_after_claim: own year", "(again & _known(since < year))", "(again & _known(since <= year))", "began_again"),
 (M, "_check_awards: 2024", '.to_numpy(dtype=bool) & (year > START)\n    _refuse', '.to_numpy(dtype=bool)\n    _refuse', "nobodys"),
 (M, "pay_after_claim: exempt", "claimed & ~late & ~exempt", "claimed & ~late", "ada_by_hand or 30_drawn or wrong_words"),
 (M, "_ranks: ends", "np.clip(ranks, RANK_CLAMP_LO, RANK_CLAMP_HI)", "np.clip(ranks, 0, 1)", "rank_by_hand"),
 (M, "law_state: 69", "age > LAST_AGE, pay", "age >= LAST_AGE, pay", "inside_or_left_out"),
 (M, "_ranks: order", "np.lexsort((weight, value))", "np.arange(len(value))", "shuffled or against_a_sum"),
 (M, "_stop: odd year", 'even = (roster["year"] % 2 == 0)', 'even = (roster["year"] % 4 == 0)', "ada_by_hand"),
 (M, "generator_for: last wages", "years = pd.Series([_BEFORE, START])", "years = pd.Series([START, START])", "does_not_fit"),
 (S, "first year", "FIRST_YEAR = 2008", "FIRST_YEAR = 2010", "never_sees"),
]
real = SourceFileLoader.get_data
plant = None
def get_data(self, path):
    data = real(self, path)
    if plant and path.endswith(plant[0]):
        new = data.replace(plant[2].encode(), plant[3].encode())
        assert data.count(plant[2].encode()) == 1, plant
        return new
    return data
SourceFileLoader.get_data = get_data
class Names:
    def __init__(self): self.failed, self.passed = [], 0
    def pytest_runtest_logreport(self, report):
        if report.failed: self.failed.append(report.nodeid.split("::")[-1])
        elif report.when == "call": self.passed += 1
for n in map(int, sys.argv[1:] or range(len(F))):
    plant = F[n]
    for name in ("tests.joined.test_pay_start_2024", "populace_dynamics.joined.pay_start_2024", "fit_pay_law_2024"):
        sys.modules.pop(name, None)
    names = Names()
    with contextlib.redirect_stdout(io.StringIO()):
        pytest.main(["-q", "-p", "no:cacheprovider", "-p", "no:xdist", "-p", "no:warnings", "--tb=no", "tests/joined/test_pay_start_2024.py", "-k", plant[4]], plugins=[names])
    print(n, plant[1], "|", "CAUGHT by " + ", ".join(names.failed[:3]) if names.failed else "SURVIVED", f"({len(names.failed)} failed, {names.passed} passed)", flush=True)
