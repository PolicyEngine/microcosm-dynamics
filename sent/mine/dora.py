"""The worked example's Dora: as the code has it, and with the cut mended."""

from harness import YEARS, project
from planted import MENDED, RECOVERY, changed

from populace_dynamics.from_2024.families import DEATHS, NUMBERS, worked_example


def main():
    widow, pay = changed("new_widow", *MENDED), changed("pay", *RECOVERY)
    for name, steps in {"as it is": {}, "the cut on the excess": widow, "and at the recovery": widow | pay}.items():
        done = project(None, DEATHS, {62}, {50}, {2024: "2", 2025: "3", 2026: "5"},
                       lambda *what: float(what == (2026, 79, "male")), table=worked_example(), **steps)
        rows = [done.tables[y].set_index("person_id").loc[NUMBERS["Dora"]] for y in YEARS]
        print(f"  Dora, {name}:", [(round(float(r.monthly_disability), 2), round(float(r.monthly_survivors), 2)) for r in rows])


if __name__ == "__main__":
    main()
