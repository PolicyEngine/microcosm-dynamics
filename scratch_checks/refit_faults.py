"""Plant one fault at a time in the refit program; its tests have to fail. The test with the real fit is left out."""
import sys
from pathlib import Path

import bite_faults as harness

harness.PROGRAM = Path("scripts/fit_gate_h1_fill_refit.py")
harness.TESTS = "tests/test_fit_gate_h1_fill_refit.py"
harness.MORE = ["-k", "not fills_equal"]
harness.FAULTS = [
    ("the early version", [("careers = read_careers(donor, donor_dir / donor.FULL_VERSION, entry)", "careers = read_careers(donor, donor_dir / donor.EARLY_VERSION, entry)")]),
    ("the early version's entry", [('entry = donor_record["versions"][donor.FULL_VERSION]', 'entry = donor_record["versions"][donor.EARLY_VERSION]')]),
    ("one fill twice", [("script.fit(name, *arrays)[0]", 'script.fit("odd_forest", *arrays)[0]')]),
    ("fills swapped", [('"odd_forest": "gate-h1-fill-odd-forest.bin"', '"odd_forest": "gate-h1-fill-pre-donor.bin"'), ('"pre_donor": "gate-h1-fill-pre-donor.bin"', '"pre_donor": "gate-h1-fill-odd-forest.bin"')]),
    ("no division", [("shares = careers.earnings / caps[None, :]", "shares = careers.earnings")]),
    ("float32", [("shares = careers.earnings / caps[None, :]", "shares = (careers.earnings / caps[None, :]).astype(np.float32)")]),
    ("another base year", [("wage_base(year) for year in years", "wage_base(max(1951, year - 1)) for year in years")]),
    ("birth year and sex swapped", [("return shares, careers.birth_year, careers.sex, careers.person_id", "return shares, careers.sex, careers.birth_year, careers.person_id")]),
    ("people reversed", [("return shares, careers.birth_year, careers.sex, careers.person_id", "return shares[::-1], careers.birth_year[::-1], careers.sex[::-1], careers.person_id[::-1]")]),
    ("a fill's size in the record", [('fill: {"file": name, "sha256": sha256[name]}', 'fill: {"file": name, "bytes": len(files[name]), "sha256": sha256[name]}')]),
    ("no software check", [("    if installed != SOFTWARE:\n        raise Stop(Exit.OTHER_SOFTWARE)\n", "")]),
    ("another scikit-learn", [('"scikit-learn": "1.8.0"', '"scikit-learn": "1.9.1"')]),
    ("the id itself", [("return hashlib.sha256((COMPUTER_SALT + own_id).encode()).hexdigest()", "return own_id")]),
    ("another salt", [('computer.v1|"', 'computer.v2|"')]),
    ("no strip", [("own_id = hardware_id().strip()", "own_id = hardware_id()")]),
    ("id in lower case", [("own_id = hardware_id().strip()", "own_id = hardware_id().strip().lower()")]),
    ("any id", [('if not re.fullmatch("[0-9A-Fa-f-]{32,36}", own_id):', "if False:")]),
    ("part of a SHA", [('re.fullmatch("[0-9a-f]{40}", commit)', 're.fullmatch("[0-9a-f]{7,40}", commit)')]),
    ("SHA with a line end", [('re.fullmatch("[0-9a-f]{40}", commit)', 're.match("[0-9a-f]{40}$", commit)')]),
    ("another commit", [("    if commit != head:\n        raise Stop(Exit.NOT_THE_HEAD)\n", "")]),
    ("another package", [('if places != [(ROOT / "src" / "populace_dynamics").resolve()]:', "if False:")]),
    ("the installed package", [('    sys.path.insert(0, str(ROOT / "src"))\n', "")]),
    ("readers' folder not set", [('    os.environ[EPUF_DIR_VARIABLE] = str(out_dir / "no-epuf-files")\n', "")]),
    ("readers' folder set late", [('    os.environ[EPUF_DIR_VARIABLE] = str(out_dir / "no-epuf-files")\n    check_package()\n', '    check_package()\n    os.environ[EPUF_DIR_VARIABLE] = str(out_dir / "no-epuf-files")\n')]),
    ("dangling link as output", [("if os.path.lexists(out_dir):", "if out_dir.exists():")]),
    ("inside git", [("        raise Stop(Exit.INSIDE_GIT)", "        pass")]),
    ("disk not checked", [("    if free < donor.FREE_BYTES_NEEDED:\n        raise Stop(Exit.DISK_TOO_FULL)\n", "")]),
    ("disk at the limit", [("if free < donor.FREE_BYTES_NEEDED:", "if free <= donor.FREE_BYTES_NEEDED:")]),
    ("early version not checked", [('for name, entry in record["versions"].items():', 'for name, entry in list(record["versions"].items())[1:]:')]),
    ("hash not compared", [('        if found != entry["sha256"]:\n            raise Stop(Exit.VERSION_CHANGED)\n', "")]),
    ("other inputs pass", [('    if record["input_sha256"] != dict(donor.INPUT_SHA256):\n        raise Stop(Exit.OTHER_INPUTS)\n', "")]),
    ("one input compared", [('if record["input_sha256"] != dict(donor.INPUT_SHA256):', 'if record["input_sha256"][donor.ANNUAL_FILE] != donor.INPUT_SHA256[donor.ANNUAL_FILE]:')]),
    ("inputs compared in any order", [('if record["input_sha256"] != dict(donor.INPUT_SHA256):', 'if set(record["input_sha256"].values()) != set(donor.INPUT_SHA256.values()):')]),
    ("partial names pass", [("    if any(name.endswith(donor.PARTIAL) for name in os.listdir(donor_dir)):\n        raise Stop(Exit.PARTIAL_NAME)\n", "")]),
    ("record's form not checked", [("    if not is_donor_record(donor, record):\n        raise Stop(Exit.DONOR_RECORD_FORM)\n", "")]),
    ("a field too many", [("set(value) == set(names)", "set(value) >= set(names)")]),
    ("true as a count", [('type(entry["people"]) is int', 'isinstance(entry["people"], int)')]),
    ("too deep a record", [("ValueError, RecursionError", "ValueError")]),
    ("counts not compared", [("            raise Stop(Exit.OTHER_COUNTS)", "            pass")]),
    ("rows not compared", [('if counts != (entry["people"], entry["earnings_rows"]):', 'if counts[0] != entry["people"]:')]),
    ("equal ids pass", [("people.person_id[1:] > people.person_id[:-1]", "people.person_id[1:] >= people.person_id[:-1]")]),
    ("sex not checked", [("            raise Stop(Exit.OTHER_SEX)", "            pass")]),
    ("sex 3 refused", [("<= {1, 2, 3}", "<= {1, 2}")]),
    ("folder made before the checks", [("        out_dir.mkdir()\n", "        out_dir.mkdir(exist_ok=True)\n")]),
    ("record named first", [("        for name in files:\n            os.replace", "        for name in reversed(files):\n            os.replace")]),
    ("renamed as written", [("            donor.write_partial(out_dir, name, content)\n        for name in files:\n", "            donor.write_partial(out_dir, name, content)\n")]),
    ("warnings shown", [('            warnings.simplefilter("ignore")\n', "")]),
    ("output not silenced", [("            with contextlib.redirect_stdout(nowhere):\n", "            with contextlib.nullcontext():\n")]),
    ("errors not silenced", [("                with contextlib.redirect_stderr(nowhere):\n", "                with contextlib.nullcontext():\n")]),
    ("nothing freed", [("            gc.collect()\n", "")]),
    ("only plain errors", [("            except BaseException:\n                code = Exit.NO_RULE\n            # What", "            except Exception:\n                code = Exit.NO_RULE\n            # What")]),
    ("number on standard output", [('say(sys.stderr, f"exit status {int(code)}")', 'say(sys.stdout, f"exit status {int(code)}")')]),
    ("no flush", [("        stream.flush()\n", "")]),
    ("broken stream left open", [("            stream.close()\n", "            pass\n")]),
    ("lost result ends well", [("        code = Exit.NOT_PRINTED\n", "        return 0\n")]),
    ("no last line", [('say(sys.stdout, *lines, "exit status 0")', "say(sys.stdout, *lines)")]),
    ("donor file's hash not printed", [('    sha256[donor.FULL_VERSION] = entry["sha256"]\n', "")]),
    ("the error's text", [("            except BaseException:\n                code = Exit.NO_RULE\n            # What", "            except BaseException as error:\n                sys.__stderr__.write(str(error))\n                code = Exit.NO_RULE\n            # What")]),
    ("the fit's second value kept", [('        "code_sha256": code_sha256,\n', '        "code_sha256": code_sha256,\n        "counts": 1,\n')]),
]

if __name__ == "__main__":
    sys.exit(harness.main())
