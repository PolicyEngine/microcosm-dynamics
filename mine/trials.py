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
        ["3.4c"],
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
    "6: the claim month": (
        [
            (
                "cola_track_a/benefits.py",
                "_MONTHS * min(claim_year - birth, 70), birth,",
                "min(840, 12 * (claim_year - birth) + int(state['claim_month'])"
                " - int(state['birth_month'])), birth,",
            )
        ],
        ["2.4c"],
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
            )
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


def main():
    _, listed = run("--collect-only", FOLDER)
    ids = {
        found[1]: found[0]
        for found in re.findall(
            r"^(\S+::(?!test_the_rest)\S+\[([^\]]+)\])$", listed, re.M
        )
    }
    bad = 0
    for group, changes, wanted in (
        ("fault", FAULTS, 1),
        ("repair", REPAIRS, 0),
    ):
        for name, (edits, checks) in changes.items():
            nodes = [ids[check] for check in checks]
            before, _ = run("--runxfail", *nodes)
            kept = {}
            try:
                for file, old, new in edits:
                    path = SRC / file
                    text = path.read_text()
                    kept.setdefault(path, text)
                    if text.count(old) != 1:
                        raise SystemExit(f"{name}: {text.count(old)} places")
                    path.write_text(text.replace(old, new))
                code, said = run("--runxfail", "--tb=line", *nodes)
            finally:
                for path, text in kept.items():
                    path.write_text(text)
            good = before == 1 - wanted and code == wanted
            bad += not good
            print("ok " if good else "BAD", group, name, checks)
            if group == "fault" or not good:
                lines = [x for x in said.splitlines() if "Error" in x]
                print("   ", *(x[:420] for x in lines[:4]), sep="\n    ")
    print("bad:", bad)
    return bad


if __name__ == "__main__":
    sys.exit(main())
