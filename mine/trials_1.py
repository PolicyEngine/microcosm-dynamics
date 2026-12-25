"""Put one change into the code, run named checks, take the change out again.

Faults have to make their check fail. Trial repairs, which are only good
enough for the case at hand, have to make their checks pass: so the checks
fail today because of the code and not because of what the tests hand in.
"""

import re
import subprocess
import sys
from pathlib import Path

SRC = Path("src/populace_dynamics")
FOLDER = "tests/known_answers"
TESTS = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]

FAULTS = {
    "bend_points takes the year before": (
        [("ss/params.py", "index_year = year - 2", "index_year = year - 3")],
        ["3.7a"],
    ),
    "disability_family_maximum gives 150 percent of the PIA": (
        [
            (
                "track_b/gross_benefits.py",
                "min(max(_DI_AIME_SHARE * earnings, amount), "
                "_DI_PIA_CAP * amount)",
                "_DI_PIA_CAP * amount",
            )
        ],
        ["4.5a"],
    ),
    "benefit_from_pia rounds once, at the end": (
        [
            (
                "starting_stock/pia.py",
                "dimes = math.floor(10 * carried * (1 + _exact(rate)))\n"
                "            carried = Fraction(dimes, 10)",
                "carried = carried * (1 + _exact(rate))",
            )
        ],
        ["6.7a"],
    ),
}

MORE_FAULTS = {
    "no year drops out of the average": (
        [
            (
                "ss/statutory_aime.py",
                "max(MINIMUM_COMPUTATION_YEARS, elapsed - reduction)",
                "max(MINIMUM_COMPUTATION_YEARS, elapsed)",
            )
        ],
        "2.4a 3.2a 3.4a 3.7a 3.8a 3.8b 3.10a 5.6c".split(),
    ),
    "one rate for all months before full age": (
        [
            (
                "ss/benefits.py",
                "later * later_rate\n\n\ndef delayed_credit(",
                "later * first_rate\n\n\ndef delayed_credit(",
            )
        ],
        ["2.3a", "2.3b", "2.4b", "4.2c"],
    ),
    "later pay never counts": (
        [
            (
                "track_b/recompute.py",
                "candidate_base if decision.applied else old_base",
                "old_base",
            )
        ],
        ["2.5a", "3.5a"],
    ),
    "the employer pays nothing": (
        [
            (
                "covered_payroll.py",
                "= employee + employer + self_employment",
                "= employee + self_employment",
            )
        ],
        ["3.3b", "6.10b"],
    ),
    "an orphan gets half": (
        [
            (
                "track_b/gross_benefits.py",
                "Fraction(3, 4) if kind is FamilyKind.SURVIVOR"
                " else Fraction(1, 2)",
                "Fraction(1, 2)",
            )
        ],
        ["4.4a", "4.5a", "4.9a", "4.all.a", "6.3a"],
    ),
    "a disabled worker's family without the cap of 150 percent": (
        [
            (
                "track_b/gross_benefits.py",
                "min(max(_DI_AIME_SHARE * earnings, amount), "
                "_DI_PIA_CAP * amount)",
                "max(_DI_AIME_SHARE * earnings, amount)",
            )
        ],
        ["5.10a"],
    ),
    "a wife gets two fifths": (
        [
            (
                "track_b/gross_benefits.py",
                "        share = Fraction(1, 2)\n",
                "        share = Fraction(2, 5)\n",
            )
        ],
        ["4.1a", "4.2a", "4.6a", "4.7a"],
    ),
    "his reduction doesn't limit the widow": (
        [
            (
                "track_b/gross_benefits.py",
                "reduced = min(reduced, limit)",
                "reduced = min(reduced, reduced)",
            )
        ],
        ["4.3a"],
    ),
    "84 months for every widow": (
        [
            (
                "track_b/gross_benefits.py",
                "value * months * rates.survivor_max_reduction / period",
                "value * months * rates.survivor_max_reduction / 84",
            )
        ],
        ["4.8a"],
    ),
    "an increase starts in January": (
        [
            (
                "track_b/gross_benefits.py",
                "eligibility_year, payment_month.year"
                " + (payment_month.month == 12)",
                "eligibility_year, payment_month.year",
            )
        ],
        ["4.9a", "6.6a"],
    ),
    "the wage year of full age counts whole": (
        [
            (
                "track_b/ret_ledger.py",
                "return sum(earnings.wages[:before], nese)",
                "return sum(earnings.wages, nese)",
            )
        ],
        ["6.2a"],
    ),
    "a divorced wife pays for his work": (
        [
            (
                "track_b/ret_ledger.py",
                "    return b.benefit_types[month - 1]"
                " is BenefitType.DIVORCED_SPOUSE and (",
                "    return False and (",
            )
        ],
        ["6.5a"],
    ),
    "increases start the year after 62": (
        [
            (
                "starting_stock/pia.py",
                "for year in range(first, last):",
                "for year in range(first + 1, last):",
            )
        ],
        ["6.1a", "6.6a", "6.7a"],
    ),
    "a fund pays half of its costs": (
        [
            (
                "trust_fund_accounts.py",
                "closing = opening + income + interest - paid",
                "closing = opening + income + interest - paid / 2",
            )
        ],
        ["6.10a"],
    ),
}

HALF_YEAR = """        chances = out
        later = np.full(len(frame), np.nan)
        for label in SEXES:
            rows = sex == label
            after = np.minimum(age + 1, MAX_AGE)
            later[rows] = by_sex[label][after[rows]]
        chances = np.where(
            out >= 1, 1.0, 1 - (1 - out) * (1 - later / 2) / (1 - out / 2)
        )
        return np.minimum(chances, 1.0)

    def __call__("""

REPAIRS = {
    "2: half a year at each of two ages": (
        [
            (
                "baselines/base.py",
                "        return out\n\n    def __call__(",
                HALF_YEAR,
            )
        ],
        ["1.6b", "1.8a"],
    ),
    "3: a year without an entry makes the PIA unknown": (
        [
            (
                "cola_track_a/benefits.py",
                "        return self.cache[key], basis\n",
                "        known = self._history(person_id)\n"
                "        if tag == 'retirement' and any(\n"
                "            y not in known for y in range(birth_ + 22, year)\n"
                "        ):\n"
                "            self.counters['level_unknown_pay'] += 1\n"
                "            return None, 'unknown'\n"
                "        return self.cache[key], basis\n",
            ),
            (
                "cola_track_a/benefits.py",
                "        key = (person_id, tag, year)\n",
                "        key = (person_id, tag, year)\n"
                "        birth_ = int(self.statics.at[person_id,"
                " 'birth_year'])\n",
            ),
        ],
        ["3.4b", "3.4c"],
    ),
    "4: the maximum follows the index": (
        [
            (
                "ss/params.py",
                "        applicable = [y for y in self.wage_base if y <= year]",
                "        if year > 2026:\n"
                "            grown = 60_600 * self.nawi[year - 2]\n"
                "            grown = grown / self.nawi[1992] / 300\n"
                "            return 300.0 * int(grown + 0.5)\n"
                "        applicable = [y for y in self.wage_base if y <= year]",
            )
        ],
        ["3.1a", "3.1b", "3.2b", "3.3a", "3.6b", "3.7b"],
    ),
    "6: the claim month, and the full age of the exact birthday": (
        [
            (
                "cola_track_a/benefits.py",
                "        factor = claiming.benefit_factor(\n"
                "            _MONTHS * min(claim_year - birth, 70), birth,"
                " self.ctx.params\n"
                "        )\n",
                "        born = 12 * birth + int(state['birth_month']) - 1\n"
                "        born -= int(state['birth_day']) == 1\n"
                "        cohort = born // 12\n"
                "        full = self.ctx.params.fra_months(cohort)\n"
                "        age = 12 * claim_year + int(state['claim_month'])\n"
                "        age -= 1 + born\n"
                "        if full < age < 840:\n"
                "            age = max(full, min(age, 12 * claim_year - born))"
                "\n"
                "        factor = claiming.benefit_factor(\n"
                "            min(age, 840), cohort, self.ctx.params\n"
                "        )\n",
            )
        ],
        ["2.3b", "2.3c", "2.4b", "2.4c"],
    ),
    "4: the maximum stands still in 2030": (
        [
            (
                "ss/params.py",
                "        applicable = [y for y in self.wage_base if y <= year]",
                "        if year > 2026:\n"
                "            best = self.wage_base_for(year - 1)\n"
                "            grown = 60_600 * self.nawi[year - 2]\n"
                "            grown = grown / self.nawi[1992] / 300\n"
                "            grown = 300.0 * int(grown + 0.5)\n"
                "            return best if year == 2030 else max(best, grown)"
                "\n"
                "        applicable = [y for y in self.wage_base if y <= year]",
            )
        ],
        ["3.9a"],
    ),
    "ten years of pay for a benefit": (
        [
            (
                "cola_track_a/benefits.py",
                "        claim_year = max(claim_year, birth"
                " + _RETIREMENT_AGE)\n",
                "        if sum(v > 0 for v in"
                " self._history(person_id).values()) < 10:\n"
                "            return None\n"
                "        claim_year = max(claim_year, birth"
                " + _RETIREMENT_AGE)\n",
            )
        ],
        ["3.8d"],
    ),
    "the larger of two benefits": (
        [
            (
                "track_b/gross_benefits.py",
                "    _refuse_household(held)\n    results = {\n"
                "        record_id: _family_benefits(\n",
                "    for person, entitlements in held.items():\n"
                "        def part(item):\n"
                "            found = _family_benefits(\n"
                "                records[item[0]].state,\n"
                "                records[item[0]].beneficiaries,\n"
                "                payment_month,\n"
                "                params,\n"
                "            )\n"
                "            return max(\n"
                "                row.whole_dollar_auxiliary\n"
                "                for row in found.beneficiaries\n"
                "                if row.beneficiary_id == person\n"
                "            )\n"
                "        best = max(entitlements, key=part)[0]\n"
                "        for record_id, _ in entitlements:\n"
                "            if record_id != best:\n"
                "                old = records[record_id]\n"
                "                records[record_id] = _replace_declared(\n"
                "                    old,\n"
                "                    beneficiaries=tuple(\n"
                "                        b for b in old.beneficiaries\n"
                "                        if b.beneficiary_id != person\n"
                "                    ),\n"
                "                )\n"
                "    results = {\n"
                "        record_id: _family_benefits(\n",
            )
        ],
        ["4.6a", "4.6b"],
    ),
    "8: people in payment have claimed": (
        [
            (
                "starting_stock/assembly.py",
                "            _link_workers(stock)\n",
                "            _link_workers(stock)\n"
                "            parts = stock.filter(like='monthly_')\n"
                "            stock['claimed'] = parts.sum(axis=1) > 0\n",
            )
        ],
        ["6.1b", "6.8c"],
    ),
    "14: her own credits come off the wife's part": (
        [
            (
                "cola_track_a/benefits.py",
                "        own_pia = self._pia_paths(own, own_start)\n",
                "        own_pia = self._worker_paths(own, own_start)\n",
            )
        ],
        ["4.2b"],
    ),
    "15: his credits reach the widow": (
        [
            (
                "cola_track_a/benefits.py",
                "                eligibility_pia=pia,\n"
                "                claim_age_factor=1.0,\n"
                "                level_basis=level_basis,\n"
                "            )\n"
                "        pia, level_basis = self._level(",
                "                eligibility_pia=pia,\n"
                "                claim_age_factor=claiming.benefit_factor(\n"
                "                    12 * (death - birth), birth,"
                " self.ctx.params\n"
                "                ),\n"
                "                level_basis=level_basis,\n"
                "            )\n"
                "        pia, level_basis = self._level(",
            )
        ],
        ["4.3b"],
    ),
    "16 and 17: the reasons count": (
        [
            (
                "starting_stock/assembly.py",
                "kind = _worker_type(monthly[0], monthly[1], age)",
                "kind = _worker_type(\n"
                "                float(row.cps_ss_reason_1 == 1),\n"
                "                monthly[1] * (row.cps_ss_reason_2 != 3),\n"
                "                age,\n"
                "            )",
            )
        ],
        ["6.2b", "6.3c"],
    ),
    "20: people outside the pay model have no known pay": (
        [
            (
                "engine/earnings_domain.py",
                "values[~membership] = 0.0",
                "values[~membership] = np.nan",
            )
        ],
        ["3.4d"],
    ),
    "24: 82 months for births in 1961": (
        [
            (
                "ss/params.py",
                "survivor_reduction_period_months: int = 84",
                "survivor_reduction_period_months: int = 82",
            )
        ],
        ["4.8b"],
    ),
    "26: fractions are refused as percents": (
        [
            (
                "track_b/gross_benefits.py",
                "        validated[year] = percent\n"
                "    years = _cola_years(eligibility_year, payment_month)",
                "        validated[year] = percent\n"
                "    if 0 < sum(validated.values()) < 5:\n"
                "        raise InvalidFamilyInput('fractions')\n"
                "    years = _cola_years(eligibility_year, payment_month)",
            ),
            (
                "track_b/recompute.py",
                '        values.append(_exact(history[year], f"COLA {year}"))\n',
                '        values.append(_exact(history[year], f"COLA {year}"))\n'
                "    if 0 < sum(values) < 1:\n"
                "        raise InvalidFamilyInput('fractions')\n",
            ),
        ],
        ["3.5b", "6.6b"],
    ),
    "46: no increase, so nothing to protect": (
        [
            (
                "track_b/gross_benefits.py",
                "rose = pia is None or prior.pia is None or pia > prior.pia",
                "rose = prior.pia is not None and pia > prior.pia",
            )
        ],
        ["6.3b", "6.5b"],
    ),
    "52: pay to the year before the claim": (
        [
            (
                "estimates/ledgers.py",
                "        if year <= claimant.claim_year\n",
                "        if year < claimant.claim_year\n",
            )
        ],
        ["2.5b", "3.5c"],
    ),
    "pay-before-22": (
        [
            (
                "estimates/career.py",
                "    coverage_start = max(OBSERVED_START_YEAR, birth_year + 22)",
                "    coverage_start = max(OBSERVED_START_YEAR, birth_year + 18)",
            )
        ],
        ["3.8c"],
    ),
    "35-years-for-all": (
        [
            (
                "cola_track_a/benefits.py",
                "                self.cache[key] = approximate_pia(\n"
                "                    self._history(person_id),\n"
                "                    birth_year=birth,\n"
                "                    computation_end_year=year,\n"
                "                    eligibility_year=year,\n"
                "                    params=self.ctx.params,\n"
                "                )\n",
                "                from populace_dynamics.ss import"
                " statutory_aime\n\n"
                "                event = 'disability_year' if tag == 'di'"
                " else 'death_year'\n"
                "                self.cache[key] = benefits.pia(\n"
                "                    statutory_aime.aime(\n"
                "                        self._history(person_id), birth,\n"
                "                        self.ctx.params, **{event: year},\n"
                "                    ),\n"
                "                    year,\n"
                "                    self.ctx.params,\n"
                "                )\n",
            )
        ],
        ["3.10b"],
    ),
}


def run(*arguments):
    done = subprocess.run(
        [*TESTS, *arguments], capture_output=True, text=True
    )
    return done.returncode, done.stdout + done.stderr


def outcomes(*nodes):
    """Each check's own outcome, and what the failures say."""
    _, said = run("--runxfail", "--tb=line", "-rpfE", *nodes)
    found = re.findall(r"^(PASSED|FAILED|ERROR) \S+\[([^\]]+)\]", said, re.M)
    return {check: word.lower() for word, check in found}, said


def main():
    _, listed = run("--collect-only", FOLDER)
    ids = {
        found[1]: found[0]
        for found in re.findall(
            r"^(\S+::(?!test_the_rest)\S+\[(\d+\.[^\]]+)\])$", listed, re.M
        )
    }
    before, _ = outcomes(FOLDER)
    bad, touched = 0, set()
    for group, changes, word in (
        ("fault", FAULTS | MORE_FAULTS, "failed"),
        ("repair", REPAIRS, "passed"),
    ):
        for name, (edits, checks) in changes.items():
            kept, missing = {}, 0
            try:
                for file, old, new in edits:
                    path = SRC / file
                    text = path.read_text()
                    kept.setdefault(path, text)
                    missing += text.count(old) != 1
                    path.write_text(text.replace(old, new))
                after, said = outcomes(*[ids[check] for check in checks])
            finally:
                for path, text in kept.items():
                    path.write_text(text)
            if group == "fault":
                touched |= set(checks)
                was = all(before[check] == "passed" for check in checks)
            else:
                was = any(before[check] == "failed" for check in checks)
            good = was and not missing
            good = good and all(after.get(check) == word for check in checks)
            bad += not good
            turned = [c for c in checks if before[c] != after.get(c)]
            print("ok " if good else "BAD", group, name, "turns", *turned)
            if not good:
                print("    text not found:", missing, "after:", after)
                lines = [x for x in said.splitlines() if "Error" in x]
                print(*(x[:400] for x in lines[:6]), sep="\n    ")
    passing = {check for check in ids if before.get(check) == "passed"}
    print("checks without a planted fault:", sorted(passing - touched))
    failing = {check for check in ids if before.get(check) == "failed"}
    tried = {check for _, checks in REPAIRS.values() for check in checks}
    print("failures without a trial repair:", sorted(failing - tried))
    print("bad:", bad)
    return bad


if __name__ == "__main__":
    sys.exit(main())
