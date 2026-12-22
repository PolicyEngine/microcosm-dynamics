"""Tests for scan_values.py. Every number here is invented."""

import hashlib
import json
import os
import random
import re
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

import scan_values

FULL, ROUNDED = "full precision", "rounded"
FRACTION = "percent as fraction"
UP, DOWN = "times a thousand", "divided by a thousand"


# The only numbers the script may give: its own counts and places.
FIELDS = (
    "list_line numbers_read numbers_searched listed counted_only min_digits source_list_line "
    "source_line source_column target_list_line target_line target_column"
).split()
SUMMARY = [
    r"^Source files: \d+, holding \d+ numbers, of which \d+ were searched for$",
    r"^Target files: \d+, holding \d+ numbers$",
    r"^Hits: \d+ \(\d+ listed for a person to judge, \d+ only counted\)$",
    r"^ +\d+ +\d+  (?:line \d+: )?(?=\D)",
    r"^  (?:sources|targets) line \d+: ",
]


def assert_prints_no_number(screen, report):
    """Once the script's own counts and places are cut out, no number is left."""
    for line in SUMMARY:
        screen = re.sub(line, "", screen, flags=re.M)
    said = json.dumps(report, ensure_ascii=False)
    said = re.sub(rf'"(?:{"|".join(FIELDS)})": \d+(?=[,}}])', "", said)
    said = re.sub(r'"sha256": (?:null|"[0-9a-f]{64}")', "", said)
    said = (screen + said).replace("Not UTF-8 text", "")
    assert [c for c in said if c.isnumeric()] == []


@pytest.mark.parametrize("leak", ["82", "8", "\uff18\uff12", "\u0668\u0662", "\u516b"])
def test_the_printing_check_catches_even_one_digit(scan, capsys, monkeypatch, leak):
    before = scan_values.summarize
    monkeypatch.setattr(scan_values, "summarize", lambda report: [*before(report), leak])
    with pytest.raises(AssertionError):
        scan("82", "61")
    with pytest.raises(AssertionError):
        assert_prints_no_number("", {"sources": [{"path": leak}]})


@pytest.fixture
def scan(tmp_path, monkeypatch, capsys):
    """Scan one source text against one target text, and check nothing leaks."""
    monkeypatch.chdir(tmp_path)

    def run(source, target, *options, source_name="s.md", target_name="t.md"):
        (tmp_path / source_name).write_text(source, encoding="utf-8")
        (tmp_path / target_name).write_text(target, encoding="utf-8")
        (tmp_path / "sources").write_text(source_name + "\n")
        (tmp_path / "targets").write_text(target_name + "\n")
        code = scan_values.main(["sources", "targets", "--report", "r.json", *options])
        out = capsys.readouterr()
        report = json.loads((tmp_path / "r.json").read_text())
        assert_prints_no_number(out.out + out.err, report)
        hits = [(h["target_line"], h["kind"]) for h in report["hits"]]
        return SimpleNamespace(code=code, report=report, hits=hits, summary=out.out)

    return run


# ---- the design's matching rules


def test_rule_full_precision(scan):
    got = scan("48.6137", "48.6137\n48.6138\n48.61370")
    assert got.hits == [(1, FULL), (3, FULL)]


def test_rule_every_rounding_down_to_two_digits(scan):
    got = scan("48.6137", "48.614\n48.61\n48.6\n49\n50\n48.62\n48", "--list-all")
    assert got.hits == [(1, ROUNDED), (2, ROUNDED), (3, ROUNDED), (4, ROUNDED)]


def test_rule_rounding_a_whole_number(scan):
    got = scan("8,461,937", "8,461,940\n8,462,000\n8,500,000\n8,000,000", "--list-all")
    assert got.hits == [(1, ROUNDED), (2, ROUNDED), (3, ROUNDED)]


def test_rule_rounding_a_tie_goes_both_ways(scan):
    got = scan("73.25", "73.3\n73.2\n73.4")
    assert got.hits == [(1, ROUNDED), (2, ROUNDED)]


@pytest.mark.parametrize("source", ["36.250", "36.25000"])
def test_rule_rounding_a_tie_that_ends_in_zeros(scan, source):
    assert scan(source, "36.2\n36.3\n36.4").hits == [(1, ROUNDED), (2, ROUNDED)]


def test_rule_rounding_carries(scan):
    got = scan("6.9973", "7.00\n6.99")
    assert got.hits == [(1, ROUNDED)]


def test_rule_percent_as_fraction(scan):
    target = "0.4861\n0.486\n0.49\n0.5"
    full, rounded = f"{FULL}, {FRACTION}", f"{ROUNDED}, {FRACTION}"
    got = scan("48.61 percent", target, "--list-all")
    assert got.hits == [(1, full), (2, rounded), (3, rounded)]
    assert scan("48.61 widgets", target, "--list-all").hits == []


def test_rule_percent_named_elsewhere_in_the_source(scan):
    source = '{\n "value": 48.61,\n "unit": "percent"\n}'
    got = scan(source, "0.4861", source_name="s.json")
    assert got.hits == [(1, f"{FULL}, {FRACTION}")]


def test_rule_thousand_either_way(scan):
    got = scan("48.613", "48,613\n0.048613\n48,600\n0.0486\n48,613,000\n4861.3")
    assert got.hits == [
        (1, f"{FULL}, {UP}"),
        (2, f"{FULL}, {DOWN}"),
        (3, f"{ROUNDED}, {UP}"),
        (4, f"{ROUNDED}, {DOWN}"),
    ]


def test_rule_lists_every_hit_near_a_financing_word(scan):
    far = "\n".join(["widgets"] * 5)
    got = scan("48.61", f"payroll\nwidgets\n49\n{far}\n49")
    assert got.hits == [(3, ROUNDED)]
    assert got.report["counts"]["listed"] == 1
    assert got.report["counts"]["counted_only"] == 1


def test_rule_near_means_two_lines_either_side(scan):
    got = scan("48.61", "49\n49\n49\ntaxable\n49\n49\n49")
    assert [line for line, _ in got.hits] == [2, 3, 5, 6]


@pytest.mark.parametrize(
    "words",
    "financing revenue taxes payroll_tax contributions funded solvency insolvent "
    "deficit shortfall surplus actuarial reserves depletion exhaustion "
    "underfunded unfunded tax-exempt taxpayers cost_rate income-rate totalRevenue taxRate trustFundRatio PAYROLL "
    "funds funding taxed taxation taxing".split(),
)
def test_rule_financing_words(scan, words):
    assert scan("48.61", f"{words}: 49").hits == [(1, ROUNDED)]


@pytest.mark.parametrize("before", ["\\n", "\\u202f", "&nbsp;", "\\"])
def test_rule_financing_word_after_an_escape(scan, before):
    # The last one is a TeX command, \\revenue, which isn't an escape at all.
    got = scan("48.61", f'["{before}revenue 49"]', target_name="t.json")
    assert got.hits == [(1, ROUNDED)]


@pytest.mark.parametrize("words", ["cost\nrate 49", "49 Income\n  Rate", "49 cost&nbsp;\nrate"])
def test_rule_financing_words_can_wrap_onto_the_next_line(scan, words):
    assert [kind for _, kind in scan("48.61", words).hits] == [ROUNDED]


def test_rule_near_a_wrapped_phrase_means_two_lines_from_either_end(scan):
    got = scan("48.61", "49\n49\n49\ncost\nrate\n49\n49\n49")
    assert [line for line, _ in got.hits] == [2, 3, 6, 7]


def test_rule_fundamental_and_syntax_are_not_financing_words(scan):
    got = scan("48.61", "fundamental 49\nsyntax 49\ncorporate 49\ntaxi 49")
    assert got.hits == [] and got.report["counts"]["counted_only"] == 4


def test_rule_lists_three_digits_and_counts_two(scan):
    got = scan("48.61", "48.6\n49")
    assert got.hits == [(1, ROUNDED)]
    assert got.report["counts"]["counted_only"] == 1


def test_rule_digits_are_the_fewer_of_kept_and_printed(scan):
    # 4,213 keeps two digits at 4,200; 12.04 keeps three at 12.0, but "12" prints two.
    assert scan("4,213", "4,200").report["counts"]["counted_only"] == 1
    assert scan("12.04", "12").report["counts"]["counted_only"] == 1
    assert scan("12.04", "12.0").hits == [(1, ROUNDED)]
    assert scan("4,200", "4200").hits == [(1, FULL)]


def test_rule_counts_what_looks_like_a_year(scan):
    got = scan("2,047", "2047\n2,047\n$2047\n2047 percent\n2047.0\n\u00a32047\n\u20ac 2047\n\u00a52047")
    assert [line for line, _ in got.hits] == [2, 3, 4, 5, 6, 7, 8]
    assert got.report["counts"]["counted_only"] == 1
    assert scan("1,899", "1899").hits == [(1, FULL)]
    assert scan("2,101", "2101").hits == [(1, FULL)]
    assert scan("1,900", "1900").hits == scan("2,100", "2100").hits == []


@pytest.mark.parametrize(
    "written",
    "$(2047) ($2047) $-2047 -$2047 $\u22122047 $**2047** 2047\u20ac 2047$. (2047)\u00a3 "
    "**2047**\u00a5 2047_\u20ac **2047**% (2047)% <b>2047</b>% 2047e0 2047k".split()
    + ["2047 **\u20ac**", "2047 (\u20ac)", "$" + " " * 9 + "2047", "$" + " " * 40 + "**2047**",
       "2047" + " " * 40 + "\u20ac", "2047\u00a3 5", "2047 $\n5", "$\u202f2047", "2047 per cent",
       "2047 **%**", "2047\nper cent", "2047-percent"]
    + ["$ (2047)", "2047 \u20ac", "2047\u00a0\u20ac", "| 2047 \u20ac | 5 |", "2047\u20ac 5", "2047 million"],
)
def test_rule_a_currency_percent_or_scale_mark_means_no_year(scan, written):
    assert scan("2,047", written).hits == [(1, FULL)]


@pytest.mark.parametrize(
    "written",
    ["2047 $5", "2047\t$5", "2047 $(5)", "2047 $-5", "2047 $\u22125", "2047 $.5", "2047 -$5", "2047, $5",
     "2047 $**7**", "2047 **$7**", "2047 *$*7", "2047 ($) 7", "2047 $ +7", "$\n2047", "2047\n$", "$\t2047",
     "$5 2047", "$5-2047", "| $ | 2047 | $ |", "<td>$</td><td>2047</td>", "(2047)", "**2047**"],
)
def test_rule_another_number_s_currency_sign_leaves_a_year_a_year(scan, written):
    got = scan("2,047", written)
    assert got.hits == [] and got.report["counts"]["counted_only"] == 1


@pytest.mark.parametrize("written", ["$\n2047", "2047\n$", "$,2047", "2047,$", "$\t2047", '"$"\n2047'])
def test_rule_a_currency_sign_in_another_csv_cell_leaves_a_year_a_year(scan, written):
    got = scan("2,047", written, target_name="t.csv")
    assert got.hits == [] and got.report["counts"]["counted_only"] == 1


@pytest.mark.parametrize("sign", ["&euro;", "&#36;", "\\u20ac"])
def test_rule_a_currency_sign_written_as_an_escape_is_not_seen(scan, sign):
    got = scan("2,047", sign + "2047")
    assert got.hits == [] and got.report["counts"]["counted_only"] == 1


def test_rule_a_year_near_a_financing_word_is_listed(scan):
    assert scan("2,047", "2047 revenue").hits == [(1, FULL)]


# ---- the two options on hits


def test_option_list_all(scan):
    got = scan("48.61", "48.6\n49", "--list-all")
    assert got.hits == [(1, ROUNDED), (2, ROUNDED)]
    assert got.report["counts"]["counted_only"] == 0


def test_option_min_digits(scan):
    source, target = "7 and 63 and 851", "7\n63\n851"
    lines = {
        n: [line for line, _ in scan(source, target, "--list-all", *n).hits]
        for n in ((), ("--min-digits", "1"), ("--min-digits", "3"))
    }
    assert list(lines.values()) == [[2, 3], [1, 2, 3], [3]]


def test_option_min_digits_must_be_at_least_one(scan, capsys):
    with pytest.raises(SystemExit) as stop:
        scan("73.914", "73.914", "--min-digits", "0")
    assert stop.value.code == 2 and "--min-digits" in capsys.readouterr().err


def test_the_report_gives_the_settings(scan):
    assert scan("73.914", "73.914").report["settings"] == {"min_digits": 2, "list_all": False}
    got = scan("73.914", "73.914", "--list-all", "--min-digits", "3")
    assert got.report["settings"] == {"min_digits": 3, "list_all": True}


# ---- written forms the README says it reads, one invented number each

# The form, its value and any other numbers in the same text.
READ = {
    "whole number": ("73914", "73914"),
    "decimal": ("73.914", "73.914"),
    "no zero before the point": (".73914", "0.73914"),
    "nothing after the point": ("73914.", "73914"),
    "zeros in front": ("00739.14", "739.14"),
    "commas": ("7,391,452.8", "7391452.8"),
    "underscores": ("7_391_452", "7391452"),
    "no-break spaces": ("7\u00a0391\u00a0452", "7391452"),
    "figure spaces": ("7\u2007391\u2007452", "7391452"),
    "thin spaces": ("7\u2009391\u2009452", "7391452"),
    "narrow no-break spaces": ("7\u202f391\u202f452", "7391452"),
    "exponent": ("7.3914e5", "739140"),
    "capital exponent with a plus": ("7.3914E+05", "739140"),
    "negative exponent": ("7.3914e-05", "0.000073914"),
    "exponent after commas": ("7,391.4e1", "73914"),
    "point then exponent": ("73914.e+02", "7391400"),
    "hyphen minus": ("-73.914", "73.914"),
    "minus sign": ("\u221273.914", "73.914"),
    "dash as minus": ("\u201373.914", "73.914"),
    "plus": ("+73.914", "73.914"),
    "negative in parentheses": ("(73.914)", "73.914"),
    "dollars": ("$73,914", "73914"),
    "dollars, spaced": ("$ 73,914", "73914"),
    "US dollars": ("US$73,914", "73914"),
    "pounds": ("\u00a373,914", "73914"),
    "euros": ("\u20ac73,914", "73914"),
    "currency code after": ("73,914 USD", "73914"),
    "thousand": ("73.914 thousand", "73914"),
    "million": ("73.914 million", "73914000"),
    "billion": ("$73.914 billion", "73914000000"),
    "trillion": ("$7.3914 Trillion", "7391400000000"),
    "hyphen and scale word": ("$73.914-million", "73914000"),
    "scale word on the next line": ("73.914\nmillion", "73914000"),
    "scale word plural": ("73.914 millions", "73914000"),
    "mn": ("73.914 mn", "73914000"),
    "bn": ("\u00a373.914bn", "73914000000"),
    "tn": ("7.3914tn", "7391400000000"),
    "k": ("73.914k", "73914"),
    "M": ("$73.914M", "73914000"),
    "m": ("\u00a373.914m", "73914000"),
    "B": ("$73.914B", "73914000000"),
    "T": ("$7.3914T", "7391400000000"),
    "letter footnote": ("73.914a", "73.914"),
    "star footnote": ("73.914*", "73.914"),
    "superscript footnote": ("73.914\u00b2", "73.914"),
    "bracket footnote": ("73.914[2]", "73.914", "2"),
    "footnote number and slash": ("73.914 2/", "73.914", "2"),
    "unit straight after": ("73.914pp", "73.914"),
    "decade": ("73910s", "73910"),
    "ordinal": ("73914th", "73914"),
    "range, first": ("73.914-81.226", "73.914", "81.226"),
    "range, second": ("81.226\u201373.914", "73.914", "81.226"),
    "slash": ("81.226/73.914", "73.914", "81.226"),
    "leader dots": ("Total.....73.914", "73.914"),
    "footnote mark before": ("*73.914", "73.914"),
    "code argument": ("Decimal('73.914')", "73.914"),
    "end of a sentence": ("It was 73.914.", "73.914"),
    "statute section": ("section 739(b)(4)", "739", "4"),
    "Markdown table": ("| rate | 73.914 |", "73.914"),
    "Markdown bold": ("**73.914**", "73.914"),
    "Markdown bold, underscores": ("__73.914__", "73.914"),
    "Markdown italic, underscores": ("_73.914_", "73.914"),
    "Markdown code": ("`73.914`", "73.914"),
    "HTML cell": ("<td>73.914</td>", "73.914"),
    "HTML superscript footnote": ("73.914<sup>2</sup>", "73.914", "2"),
    "HTML minus": ("&minus;73.914", "73.914"),
    "HTML space before a scale word": ("73.914&nbsp;million", "73914000"),
    "HTML space as a decimal code": ("73.914&#160;million", "73914000"),
    "HTML space as a hex code": ("73.914&#xA0;million", "73914000"),
    "bold, then a scale word": ("**$73.914** million", "73914000"),
    "italic, then a scale word": ("_73.914_ million", "73914000"),
    "code, then a scale word": ("`73.914` million", "73914000"),
    "scale word in bold": ("73.914 **million**", "73914000"),
    "HTML tag, then a scale word": ("<b>73.914</b> million", "73914000"),
    "scale word in the next HTML cell": (
        '<td>73.914</td><td id="u81">million</td>', "73914000"),
    "Markdown italic, no zero": ("_.73914_", "0.73914"),
    "minus sign in the exponent": ("7.3914e\u22125", "0.000073914"),
    "dash in the exponent": ("7.3914e\u20135", "0.000073914"),
    "underscores between any digits": ("73_91_4", "73914"),
    "parentheses, then a scale word": ("$(73.914) million", "73914000"),
    "TeX space, then a scale word": ("73.914~million", "73914000"),
    "TeX thin space, then a scale word": ("73.914\\,million", "73914000"),
    "TeX number, then a scale word": ("\\num{73.914} million", "73914000"),
    "TeX math, then a scale word": ("$73.914$ million", "73914000"),
    "tab-separated": ("81\t73.914\t82", "73.914", "81", "82"),
    "date, compact": ("73910614", "73910614"),
    "multiple": ("73.914x", "73.914"),
    "per something": ("73.914/hour", "73.914"),
    "color code, digits only": ("#739146", "739146"),
    "100 digits": ("4" * 100, "4" * 100),
    "TeX number": ("\\num{73.914}", "73.914"),
    "range after a letter e": ("81.226e\u201373.914", "73.914", "81.226"),
    "range after a letter e, commas": ("4,213e-4,350e", "4213", "4350", "350"),
    "exponent or range, commas": ("7.3914e-10,851", "7.3914", "10851", "851"),
    "exponent or range, a point": ("7.3914e-5.3", "7.3914", "5.3"),
    "plus after a letter e, commas": ("7.3914e+10,851", "73914000000", "851"),
    "exponent with a zero in front, then a footnote": ("7.3914e-05.3", "0.000073914"),
    "no-break space, then commas": ("Table 3\u00a0482,913", "482913", "3"),
    "seven groups": ("7,391,452,863,274,685,196", "7391452863274685196"),
    "no-break space after a label, commas": ("Q3\u00a0482,913", "482913"),
}


@pytest.mark.parametrize("form", READ.values(), ids=READ)
def test_form_read(scan, form):
    written, value, *others = form
    assert (1, FULL) in scan(value, written).hits
    assert_reads(scan, written, [value, *others])


def assert_reads(scan, written, values):
    """The text holds these numbers and no more."""
    got = scan(written, "\n".join(values) or "0", "--list-all", "--min-digits", "1")
    assert got.report["sources"][0]["numbers_read"] == len(values)
    assert {line for line, kind in got.hits if kind == FULL} == set(range(1, len(values) + 1))


@pytest.mark.parametrize("written", ["No.739", "Total.....739", "Total.....7_39", "x.739e0", "No.739."])
def test_form_a_whole_number_after_a_point_is_tried_both_ways(scan, written):
    assert scan(written, "739\n0.739\n7.39\n73.9").hits == [(1, FULL), (2, FULL)]


def test_form_a_whole_number_after_a_point_is_tried_both_ways_with_its_scale_word(scan):
    got = scan("No.739 million", "739000000\n739000\n739\n0.739\n7390")
    assert got.hits == [(1, FULL), (2, FULL), (3, FULL), (4, FULL)]


@pytest.mark.parametrize("word", ["thouſand", "mıllion"])
def test_form_a_scale_word_in_other_letters_is_not_one(scan, word):
    assert scan(f"73.914 {word}", "73914\n73914000\n73.914").hits[-1:] == [(3, FULL)]


@pytest.mark.parametrize("written", ["Total.....73.914", "Total.....7,391"])
def test_form_a_number_with_a_point_or_comma_after_leader_dots_has_one_value(scan, written):
    assert scan(written, "0.73914\n0.7391", "--list-all").hits == []


def test_form_with_a_scale_word_is_also_tried_as_printed(scan):
    assert scan("73.914", "73.914 million").hits == [(1, FULL)]
    assert scan("73.914 million", "73.914").hits == [(1, FULL)]


def test_form_numbers_between_a_number_and_its_scale_word_are_still_read(scan):
    got = scan("81.226", '<td>73.914</td><td width="81.226">million</td>')
    assert got.hits == [(1, FULL)] and got.report["targets"][0]["numbers_read"] == 2


PERCENT = {
    "percent sign": "73.914%",
    "percent sign, spaced": "73.914 %",
    "percent sign in TeX": "73.914\\%",
    "percent": "73.914 percent",
    "per cent": "73.914 per cent",
    "per centum": "73.914 per centum",
    "pct": "73.914 pct",
    "percentage points": "73.914 percentage points",
    "in a table's header": "| Rate (percent) |\n|---|\n| 73.914 |",
    "in a JSON name": '{"taxRatePercent": 73.914}',
    "in a column name": "rate_pct\n73.914",
    "per cent in a column name": "rate_per_cent\n73.914",
    "over two lines": "73.914 per\ncent",
    "after an escape": '"73.914\\nper cent"',
    "HTML space inside": "73.914 per&nbsp;cent",
}


@pytest.mark.parametrize("written", PERCENT.values(), ids=PERCENT)
def test_form_percent(scan, written):
    assert scan(written, "0.73914").hits == [(1, f"{FULL}, {FRACTION}")]


def test_percentile_does_not_make_a_percent(scan):
    assert scan("73.914 at the 90th percentile", "0.73914").hits == []


SEPARATE, JOINED = ["851", "739"], ["851739"]
COMMAS = {
    "CSV cells": ("s.csv", "a,851,739,b", SEPARATE),
    "CSV first cells": ("s.csv", "851,739", SEPARATE),
    "CSV quoted cell": ("s.csv", 'a,"851,739",b', JOINED),
    "CSV doubled quote": ("s.csv", 'a,"5"" 851,739",b', JOINED),
    "CSV quote after a space": ("s.csv", 'a, "851,739"', JOINED),
    "CSV quote after a semicolon": ("s.csv", 'a;"851,739"', JOINED),
    "CSV quote inside a cell": ("s.csv", 'about "851,739",b', JOINED),
    "CSV cell over two lines": ("s.csv", 'a; "about\n851,739"', JOINED),
    "CSV inch marks": ("s.csv", '5" pipe,851,739,or 8" pipe', SEPARATE),
    "JSON list": ("s.json", "[851,739]", SEPARATE),
    "JSON string": ("s.json", '{"a\\"b": "851,739"}', JOINED),
    "JSON lines": ("s.jsonl", "[851,739]\n[851,739]", SEPARATE),
    "notebook data": ("s.ipynb", '{"data": [851,739]}', SEPARATE),
    "notebook code": ("s.ipynb", '{"source": ["x = [851,739]"]}', JOINED),
    "Python tuple": ("s.py", "x = (851,739)", SEPARATE),
    "Python string": ("s.py", "x = 'about 851,739'", JOINED),
    "Python string over two lines": ("s.py", "x = 'about \\\n851,739'", JOINED),
    "Python docstring": ("s.py", '"""It\'s\n851,739"""', JOINED),
    "Python comment": ("s.py", "x = 1  # it's 851,739", JOINED),
    "text": ("s.txt", "851,739", JOINED),
    "HTML": ("s.html", "<td>851,739</td>", JOINED),
    "list that isn't thousands": ("s.md", "851,739,26", SEPARATE),
    "list led by four digits": ("s.md", "4066,851,739", SEPARATE),
    "list led by a zero": ("s.md", "0,851,739", SEPARATE),
    "list with spaces": ("s.md", "851, 739", SEPARATE),
}


@pytest.mark.parametrize("name, written, values", COMMAS.values(), ids=COMMAS)
def test_form_commas(scan, name, written, values):
    found = scan(written, "851\n739\n851739", source_name=name).hits
    lines = [line for line, kind in found if kind == FULL]
    assert sorted(set(lines)) == ([1, 2] if values == SEPARATE else [3])


@pytest.mark.parametrize("ending", "csv CSV json jsonl ndjson geojson ipynb py".split())
def test_form_commas_separate_in_every_extension_the_readme_names(scan, ending):
    got = scan("851,739", "851\n739\n851739", source_name=f"s.{ending}")
    assert got.hits == [(1, FULL), (2, FULL)]


@pytest.mark.parametrize("escape", ["\\n", "\\t", "\\r", "\\u2212", "\\u00a0", "\\xa0"])
def test_form_after_an_escape_in_a_string(scan, escape):
    got = scan("73.914", f'{{"note": "rate{escape}73.914"}}', target_name="t.json")
    assert got.hits == [(1, FULL)]
    assert got.report["hits"][0]["target_column"] == 15 + len(escape)


@pytest.mark.parametrize("name, written", [
    ("t.csv", '"5"" pipe\n851,739",b'), ("t.csv", 'a,"5"" pipe\n851,739",b'), ("t.py", 'x = "about \\\n851,739"')])
def test_form_quoted_text_can_span_lines(scan, name, written):
    assert scan("851739", written, target_name=name).hits == [(2, FULL)]


def test_a_stray_quote_in_a_csv_cell_ends_with_its_line(scan):
    got = scan("851", 'a "wide,1\n851,739\n"b",2', target_name="t.csv")
    assert got.hits == [(2, FULL)]


def test_form_date_parts(scan):
    got = scan("1987-06-14", "1987\n6\n14", "--list-all", "--min-digits", "1")
    assert got.report["sources"][0]["numbers_read"] == 3
    assert got.hits == [(1, FULL), (2, FULL), (3, FULL)]


def test_form_time_parts(scan):
    assert scan("at 17:39", "17\n39", "--list-all").hits == [(1, FULL), (2, FULL)]


# ---- written forms the README says it doesn't read

# The form, a value it might have had, and the numbers read instead.
UNREAD = {
    "words": ("seventy-three", "73", ""),
    "fraction as a value": ("3/8 of it", "0.375", "3 8"),
    "fraction sign": ("73\u00bd", "73.5", "73"),
    "plain spaces": ("7 391 452", "7391452", "7 391 452"),
    "apostrophes": ("7'391'452", "7391452", "7 391 452"),
    "TeX comma": ("7{,}391{,}452", "7391452", "7 391 452"),
    "points as separators": ("7.391.452", "7391452", ""),
    "points as separators, pieces": ("7.391.452", "391", ""),
    "version or dotted date": ("73.91.4066", "73.91", ""),
    "decimal comma": ("73,91", "73.91", "73 91"),
    "other grouping": ("73,91,452", "7391452", "73 91 452"),
    "letter straight before": ("FY73914", "73914", ""),
    "in a name": ("rate_73914", "73914", ""),
    "in a name, after the point": ("rate_73.914", "914", ""),
    "underscore then letter": ("73914_rate", "73914", ""),
    "underscore after the point": ("0.739_146", "0.739146", ""),
    "scale word shared by a range": ("73.914 to 81.226 million", "73914000", "73.914 81226000"),
    "TeX space as separator": ("73\\,914", "73914", "73 914"),
    "hex": ("0x73914", "73914", ""),
    "code or hash": ("73914ab5c", "73914", ""),
    "exponent over three digits": ("739e1234", "739", ""),
    "more than 100 digits": ("4" * 101, "4" * 101, ""),
    "wide digits": ("\uff17\uff13\uff19", "739", ""),
    "times ten to a power": ("7.3914 \u00d7 10^5", "739140", "7.3914 10 5"),
    "split by a tag": ("73<b>.914</b>", "73.914", "73 .914"),
    "HTML space as separator": ("7&nbsp;391&nbsp;452", "7391452", "7 391 452"),
    "escaped space as separator": ("7\\u202f391\\u202f452", "7391452", "7 391 452"),
    "middle dot as the point": ("73\u00b7914", "73.914", "73 914"),
    "multiplication written with x": ("73914x851", "73914", ""),
    "day or hour in a joined date and time": ("2047-06-73T91:20", "73", "2047 6 20"),
    "footnote number straight after": ("73.9148", "73.914", "73.9148"),
    "footnote number after a full stop": ("It was 73.914.2", "73.914", ""),
    "list with no spaces, in text": ("851,739", "851", "851739"),
    "M or other letter after a space": ("73.914 M", "73914000", "73.914"),
    "hundred": ("73.914 hundred", "7391.4", "73.914"),
    "scale word after a footnote": ("73.914[2] million", "73914000", "73.914 2"),
    "word that starts like a scale word": ("73.914 millionaires", "73914000", "73.914"),
    "unit that starts like a scale letter": ("73.914mm", "73914000", "73.914"),
    "percent sign as an HTML code": ("73.914&#37;", "0.73914", "73.914"),
    "per hundred": ("73.914 per 100", "0.73914", "73.914 100"),
    "header in millions": ("(in millions)\n73.914", "73914000", "73.914"),
    "letter before a number with commas": ("FY73,914", "914", ""),
    "x after a number with commas": ("73,914x8", "73914", ""),
    "name before a decimal": ("rate_7.3914e-05", "5", ""),
    "signed exponent over three digits": ("7.3914e-1234", "1234", ""),
    "no zero, underscore after the point": (".739_146", "739146", ""),
    "points as separators, decimal comma": ("7.391.452,85", "85", ""),
    "underscore in the exponent": ("7.3914e1_0", "73914000000", ""),
    "one point, then a decimal comma": ("7.391,45", "7391.45", "7.391 45"),
    "escaped minus in an exponent": ("7.3914e\\u22125", "0.000073914", "7.3914 5"),
    "percent sign as an escape": ("73.914\\u0025", "0.73914", "73.914"),
    "range after a letter e, no point or comma": ("482e\u2013517", "517", "482e-517"),
    "no-break space after a label": ("Q3\u00a0482.5", "482.5", ""),
    "digit from another script after a comma": ("73,\uff1914", "73", ""),
    "digit from another script at the end": ("73,914\uff19", "73914", "73"),
    "eight groups or more": ("7,391,452,863,274,685,196,317", "7391452863274685196317", "7 391 452 863 274 685 196 317"),
    "space mark, then a decimal comma and three digits": ("7\u202f391,452", "7391.452", "7 391452"),
    "other hyphens in an exponent": ("7.3914e\u20115", "0.000073914", "7.3914 5"),
    "times ten to a power, with the letter x": ("7.3914x10^5", "739140", "5"),
}


# Copies in forms it does read that still aren't matched.
UNMATCHED = {
    "fraction copied as a percent": ("0.73914", "73.914 percent"),
    "basis points": ("0.73914 percent", "73.914 basis points"),
    "truncated": ("73.918", "73.91"),
    "rounded twice": ("73.9146", "73.92"),
    "one digit": ("73.914", "70"),
    "zero": ("0.000", "0"),
}


@pytest.mark.parametrize("written, value, instead", UNREAD.values(), ids=UNREAD)
def test_form_not_read(scan, written, value, instead):
    assert scan(written, value, "--list-all", "--min-digits", "1").hits == []
    assert_reads(scan, written, instead.split())


@pytest.mark.parametrize("written, value", UNMATCHED.values(), ids=UNMATCHED)
def test_copy_missed(scan, written, value):
    assert scan(written, value, "--list-all", "--min-digits", "1").hits == []


NUMBERS = ["73914", "7,391", "73,914", "739,146", "7,391,452.8", "73.914", "73_914", "7_39", "73914.",
           "7\u00a0391\u00a0452", "7.3914e5", "7.3914e-05", "7.3914E+05", "7.3914e\u22125", "7,391.4e-1",
           "73914.e+02", "7.3914e-1234", "73914.e-1234", "7.391.452", "7.391.452,85", "4" * 101]


@pytest.mark.parametrize("around", ["FY{}", "rate_{}", "FY26_{}", "{}x8", "{}ab5c", "{}_rate", "{}x8,263", "0x{}"])
def test_a_rejected_number_is_dropped_whole(scan, around):
    for number in NUMBERS + [".73914", ".739_146", ".7391e-1234"] * around.startswith("{"):
        got = scan("63", around.format(number), "--expect-no-numbers", "t.md")
        assert got.report["targets"][0]["numbers_read"] == 0, number


@pytest.mark.parametrize("written, instead", [
    ("FY2023,345", "345"), ("FY26,851,73", "851 73"), ("rate_73.914,851", "851"), ("73914x8516,739", "739"),
    ("FY05,851", "851"), ("FY26, 851", "851"), ("851,739,26x8", "851 739"), ("1e-4477,851", "851"),
    ("(FY26)851", "851"), ("x.e-851", "851"), ("FY2023,851", "851"), ("FY26-851", "851")])
def test_a_rejected_number_doesn_t_take_its_neighbors_with_it(scan, written, instead):
    assert_reads(scan, written, instead.split())


@pytest.mark.parametrize("sign", "-\u2013\u2212")
@pytest.mark.parametrize("written, values", [
    ("81.226e-73.914", "81.226 73.914"), ("4,213e-4,350e", "4213 4350 350"), ("482E-73.914", "482 73.914"),
    ("482.e-73.914", "482 73.914"), ("81.226e-1,234,567", "81.226 1234567 234 567"), ("482e-4477.5", "482 4477.5"),
    (".482e-73.914", ".482 73.914"), ("81.226e-73.914 million", "81.226 73914000"),
    ("81.226e-73.914e-5", "81.226 73.914e-5"), ("FY26e-73.914", "73.914"), ("rate_7.3914e-4,350", "4350 350"), ("81.226e-0.5", "81.226 0.5"),
    ("81.226e-73.91\uff14", "81.226"), ("81.226e-7\uff13.914", "81.226"), ("81.226e-4,35\uff10", "81.226"), ("81.226e-73.\uff1914", "81.226")])
def test_a_number_after_a_letter_e_that_can_end_a_range_is_read(scan, sign, written, values):
    assert_reads(scan, written.replace("e-7", f"e{sign}7").replace("e-4", f"e{sign}4").replace("e-1", f"e{sign}1")
                 .replace("E-", f"E{sign}"), values.split())


@pytest.mark.parametrize("sign", "-\u2013\u2212")
@pytest.mark.parametrize("written, values, exponents", [
    ("7.3914e-10,851", "7.3914 10851 851", "7.3914e-10"), ("7.3914e-5.3", "7.3914 5.3", "7.3914e-5"),
    ("7.3914e-10,851,739", "7.3914 10851739 851 739", "7.3914e-10"), ("7.3914e-10,851.5", "7.3914 10851.5 851.5", "7.3914e-10"),
    ("73914.e-10,851", "73914 10851 851", "73914e-10"), ("7,391e-10,851", "7391 10851 851", "7391e-10"),
    ("81.226e-4,213e-7,851", "81.226 4213 213 7851 851", "81.226e-4 4213e-7 213e-7"),
    ("7.3914e-10,851 million", "7.3914 10851 851", "7.3914e-10 851e6 10851e6"),
    ("7.3914e-10,851x8", "7.3914", "7.3914e-10"), ("7.3914e-100.5", "7.3914 100.5", "7.3914e-100"),
    ("No.739e-10,851", "739 10851 851", ".739 739e-10 .739e-10")])
def test_a_number_after_a_letter_e_that_can_be_an_exponent_too_is_read_both_ways(scan, sign, written, values, exponents):
    written = written.replace("e-", f"e{sign}")
    assert_reads(scan, written, values.split())
    for value in exponents.split():
        assert (1, FULL) in scan(written, value).hits and (1, FULL) in scan(value, written).hits, value


def test_a_number_read_two_ways_is_one_hit_at_its_own_place(scan):
    got = scan("7.3914 and 7.3914e-10 and 851", "7.3914e-10,851").report
    assert [(h["source_column"], h["target_column"]) for h in got["hits"]] == [(1, 1), (12, 1), (27, 12)]


def test_a_year_that_may_have_an_exponent_is_no_year(scan):
    assert scan("2,047", "2047e-10,851").hits == [(1, FULL)]


@pytest.mark.parametrize("written, unread", [("482e-4477.5", "482e-447 482e-4477"), ("81.226e-7\uff13.914", "81.226e-7 81.226e-73"),
    ("7.3914e5e-10,851", "7.3914e-10 7.3914")])
def test_what_cannot_be_an_exponent_is_not_read_as_one(scan, written, unread):
    assert scan(written, unread.replace(" ", "\n"), "--list-all").hits == []


@pytest.mark.parametrize("written, values", [
    ("7.3914e+10,851", "7.3914e10 851"), ("7.3914e+10,851,739", "7.3914e10 851 739"), ("81.226e+73.914", "81.226e73"),
    ("7.3914E+5.3", "7.3914e5"), ("73914.e+10,851", "73914e10 851"), ("FY26e+73.914", ""), ("rate_7.3914e+10,851", "")])
def test_a_plus_after_a_letter_e_always_starts_an_exponent(scan, written, values):
    assert_reads(scan, written, values.split())
    assert scan(written, "7.3914 81.226 73914 10851 73.914 5.3".replace(" ", "\n"), "--list-all", "--expect-no-numbers", "s.md").hits == []


@pytest.mark.parametrize("sign", "-\u2013\u2212+")
@pytest.mark.parametrize("written, values", [
    ("7.3914e-05.3", "7.3914e-5"), ("7.3914E-010.25", "7.3914e-10"), ("7,391.e-05.3", "7391e-5"), ("7.3914e-00.5", "7.3914"),
    ("7.3914e-05.3 and 851", "7.3914e-5 851"), ("FY7.3914e-05.3", "")])
def test_a_number_after_a_letter_e_that_starts_with_zero_is_an_exponent(scan, sign, written, values):
    written = written.replace("e-", f"e{sign}").replace("E-", f"E{sign}")
    assert_reads(scan, written, (values if sign != "+" else values.replace("e-", "e")).split())


@pytest.mark.parametrize("sign", "-\u2013\u2212")
@pytest.mark.parametrize("written, values", [
    ("7.3914e-5.", "7.3914e-5"), ("7.3914e-5, 851", "7.3914e-5 851"), ("7.3914e-05,851", "7.3914e-5 851"),
    ("7.3914e-5,2047", "7.3914e-5 2047"), ("7.3914e-5,85", "7.3914e-5 85"), ("7.3914e-5,851,73", "7.3914e-5 851 73"),
    ("7.3914e-5\u00a0851", "7.3914e-5 851"), ("7.3914e-5-851", "7.3914e-5 851"), ("1e-4477,851", "851")])
def test_an_exponent_that_can_be_one_stays_one(scan, sign, written, values):
    assert_reads(scan, written.replace("e-", f"e{sign}"), values.split())


@pytest.mark.parametrize("hyphen", "\u2010\u2011\uff0d")
def test_other_hyphens_start_no_exponent(scan, hyphen):
    assert_reads(scan, f"7.3914e{hyphen}5", ["7.3914", "5"])


def test_an_exponent_in_a_csv_ends_with_its_cell(scan):
    got = scan("0.000073914 and 851", "7.3914e-5,851", target_name="t.csv")
    assert got.hits == [(1, FULL), (1, FULL)] and got.report["targets"][0]["numbers_read"] == 2


@pytest.mark.parametrize("space", "\u00a0\u2007\u2009\u202f")
@pytest.mark.parametrize("written, values", [
    # Not one number, so the two sides are read on their own.
    ("Q3 482,913", "482913"), ("rate_3 482,913.5", "482913.5"), ("Q3 482,913,264", "482913264"),
    ("73x3 482,913", "482913"), ("Q3 482 91", "482 91"), ("Q3 482,913x8", ""), ("Q3 482,\uff1913", ""),
    # These could be one number.
    ("Q3 482.5", ""), ("Q3 482", ""), ("Q3 482 913", ""), ("Q3 482,91", "91"), ("Q3 482,9134", "9134"),
    ("Q3 482x8,263", ""), ("FY7,482 913", "913"), ("Q3 482,913,26", "482 913 26")])
def test_a_space_mark_joins_only_what_could_be_one_number(scan, space, written, values):
    assert_reads(scan, written.replace(" ", space), values.split())


@pytest.mark.parametrize("space", "\u00a0\u2007\u2009\u202f")
@pytest.mark.parametrize("written, values", [
    ("Table 3~482,913", "3 482913"), ("Figure 12~482,913.5", "12 482913.5"), ("73~482,913,264", "73 482913264"),
    ("3~482,913 million", "3 482913"), ("7~391~482,913", "7 391 482913"), ("739~482,913x8", "739"), ("3~482,9１3", "3"),
    # Here the comma groups nothing, so the space mark still can.
    ("3~482,91", "3482 91"), ("3~482,9134", "3482 9134"), ("3~482,913,26", "3482 913 26"), ("3~082,913", "3082 913"),
    ("3~482, 913", "3482 913"), ("3~482.5", "3482.5"), ("7,482~913", "7482 913")])
def test_one_number_never_mixes_a_space_mark_and_a_comma(scan, space, written, values):
    assert_reads(scan, written.replace("~", space), values.split())


def test_two_different_space_marks_in_a_plain_number_are_read_as_before(scan):
    assert_reads(scan, "3\u00a0482\u2009913", ["3482", "913"])


# 5: at most six groups after the first
LONG = "7 391 452 863 274 685 196 317 528"


@pytest.mark.parametrize("mark", ",\u00a0\u2007\u2009\u202f")
def test_a_number_has_at_most_six_groups_after_the_first(scan, mark):
    groups = LONG.split()
    assert_reads(scan, mark.join(groups[:7]), ["".join(groups[:7])])
    for count in 8, 9:
        assert_reads(scan, mark.join(groups[:count]), groups[:count])
    assert_reads(scan, "x" + mark.join(groups[:7]), [])
    assert_reads(scan, "x" + mark.join(groups[:8]), groups[1:8])
    assert_reads(scan, "7,391,452,863 274,685,196,317".replace(" ", "\u00a0" if mark == "," else mark), ["7391452863", "274685196317"])
    assert_reads(scan, "2047 " + mark.join(groups[:7]) + ", 851", ["2047", "".join(groups[:7]), "851"])


@pytest.mark.parametrize("mark", "\u00a0\u2007\u2009\u202f")
def test_what_stands_before_seven_groups_is_not_one_of_them(scan, mark):
    groups = LONG.split()[1:8]
    for before in "2047", "05", "73.914":
        assert_reads(scan, mark.join([before, *groups]), [before, "".join(groups)])


def test_two_different_space_marks_do_not_make_one_number(scan):
    assert_reads(scan, "Q3\u00a0482\u2009913", ["482913"])


@pytest.mark.parametrize("written", [
    "７３9", "73９", "７３.914", "7.３914", "7٣,914", "73,９14", "7,391,４52", "851,７３９", "7.3914e-５",
    "7\u2009３91", "7.3914e\u2212５", "7.3914e-５５５５", "７e-5", "739.e+５", "73９.e+5"])
def test_a_number_that_mixes_in_other_scripts_is_dropped_whole(scan, written):
    assert_reads(scan, written, [])


@pytest.mark.parametrize("zero", "\uff10\u0660\u0966")
def test_one_digit_of_another_script_anywhere_drops_the_whole_number(scan, zero):
    for number in NUMBERS[:-1] + [".73914", "7.3914e05", "7.391e-1", "73_91_4"]:
        for at, digit in enumerate(number):
            if digit.isdecimal():
                mixed = number[:at] + chr(ord(zero) + int(digit)) + number[at + 1:]
                got = scan("63", f"a {mixed} b", "--expect-no-numbers", "t.md")
                assert got.report["targets"][0]["numbers_read"] == 0, ascii(mixed)


@pytest.mark.parametrize("written, values", [
    ("851,739,\uff126", "851 739"), ("73,９1", "73"), ("73, ９14", "73"), ("73-９14", "73"), ("73,914９", "73"),
    ("851 and 73,９14", "851"), ("7\u00a0391\u2007４52", "7391")])
def test_a_mixed_number_leaves_its_neighbors(scan, written, values):
    assert_reads(scan, written, values.split())


def test_a_rejected_number_in_a_csv_ends_with_its_cell(scan):
    got = scan("851 and 739", "FY26,851\n739,146x8", target_name="t.csv")
    assert got.hits == [(1, FULL), (2, FULL)] and got.report["targets"][0]["numbers_read"] == 2


def test_a_hit_on_an_italic_number_gives_the_column_of_its_point(scan):
    hit = scan("0.6285 6285", "_.6285_").report["hits"]
    assert [(h["source_column"], h["target_column"]) for h in hit] == [(1, 2)]


def test_the_readme_lists_exactly_the_forms_tested_here():
    text = Path(__file__).with_name("README.md").read_text(encoding="utf-8")
    sections = re.split(r"^#+ (.+)\n", text, flags=re.M)
    tables = dict(zip(sections[1::2], sections[2::2]))
    for title, forms in {
        "Forms it reads": READ,
        "Commas between digits": COMMAS,
        "Percents": PERCENT,
        "Forms it doesn't read": UNREAD,
        "Copies it misses even so": UNMATCHED,
    }.items():
        rows = re.findall(r"^\| ([^|]+?) \|", tables[title], re.M)
        assert sorted(rows[1:]) == sorted(forms), title
    rows = re.findall(r"^\| ([^|]+?) \| .* \| (?:nothing|not .*) \|$", tables["Forms it doesn't read"], re.M)
    assert sorted(rows) == sorted(name for name, (*_, instead) in UNREAD.items() if not instead)


# ---- the report, the files and the exit code


@pytest.fixture
def run(tmp_path, monkeypatch, capsys):
    """Scan several files at once. A value of None lists a path without a file."""
    monkeypatch.chdir(tmp_path)

    def go(sources, targets, *options):
        for listed, files in (("sources", sources), ("targets", targets)):
            for name, body in files.items():
                if body is not None:
                    data = body if isinstance(body, bytes) else body.encode()
                    (tmp_path / name).write_bytes(data)
            (tmp_path / listed).write_text("".join(f"{n}\n" for n in files))
        code = scan_values.main(["sources", "targets", "--report", "r.json", *options])
        out = capsys.readouterr()
        report = json.loads((tmp_path / "r.json").read_text())
        assert_prints_no_number(out.out + out.err, report)
        return SimpleNamespace(code=code, report=report, summary=out.out)

    return go


def test_report_files_hits_and_counts(run):
    s1, s2 = "a 73.914\nb 6.2085 and 6.2085\n", "| 44 |\n"
    t1, t2 = "x\n  73.914 then 73.91\n", "44\n"
    got = run({"s1": s1, "s2": s2}, {"t1": t1, "t2": t2, "t3": "5150"})
    digest = {n: hashlib.sha256(b.encode()).hexdigest() for n, b in [("s1", s1), ("t1", t1)]}
    assert got.report["sources"][0] == {
        "list_line": 1, "path": "s#", "sha256": digest["s1"], "numbers_read": 3, "numbers_searched": 3}
    assert got.report["targets"][0] == {
        "list_line": 1, "path": "t#", "sha256": digest["t1"], "numbers_read": 2}
    place = {"source": "s#", "source_list_line": 1, "source_line": 1, "source_column": 3,
             "target": "t#", "target_list_line": 1, "target_line": 2}
    assert got.report["hits"] == [
        place | {"target_column": 3, "kind": FULL},
        place | {"target_column": 15, "kind": ROUNDED},
    ]
    assert got.report["counts"] == {
        "listed": 2,
        "counted_only": 1,
        "by_kind": {
            FULL: {"listed": 1, "counted_only": 1},
            ROUNDED: {"listed": 1, "counted_only": 0},
        },
        "by_target": [
            {"list_line": 1, "path": "t#", "listed": 2, "counted_only": 0},
            {"list_line": 2, "path": "t#", "listed": 0, "counted_only": 1},
            {"list_line": 3, "path": "t#", "listed": 0, "counted_only": 0},
        ],
    }
    assert got.code == 0


def test_a_hit_names_the_list_lines_of_its_files(run):
    got = run({"s1": "851", "s2": "73.914"}, {"t1": "44", "t2": "44", "t3": "73.914"})
    assert [(h["source_list_line"], h["target_list_line"]) for h in got.report["hits"]] == [(2, 3)]


def test_each_source_number_and_target_number_pair_is_one_hit(run):
    got = run({"s": "7.391 million\n7.391 million"}, {"t": "7.391 million"})
    assert [(h["source_line"], h["kind"]) for h in got.report["hits"]] == [(1, FULL), (2, FULL)]


def test_lines_count_the_same_with_a_byte_mark_and_windows_ends(run):
    got = run({"s": "73.914"}, {"t": b"\xef\xbb\xbf73.914\r\n\r\nx 73.914\r73.914"})
    places = [(h["target_line"], h["target_column"]) for h in got.report["hits"]]
    assert places == [(1, 1), (3, 3), (4, 1)]


GOOD = {"ok": "73.914"}


def test_files_without_numbers_fail_unless_expected(run):
    files = {"s": "73.914", "words": "none here"}, GOOD | {"blank": ""}
    got = run(*files)
    assert got.code == 1
    assert [(f["list"], f["path"], f["expected"]) for f in got.report["no_numbers"]] == [
        ("sources", "words", False), ("targets", "blank", False)]
    assert run(*files, "--expect-no-numbers", "words").code == 1
    assert run(*files, "--expect-no-numbers", "words", "--expect-no-numbers", "./blank").code == 0


def test_a_source_with_nothing_to_search_for_fails(run):
    got = run({"s": "7 and 0"}, GOOD)
    assert got.code == 1 and got.report["no_numbers"][0]["path"] == "s"
    assert got.report["sources"][0]["numbers_read"] == 2
    assert got.report["sources"][0]["numbers_searched"] == 0


def test_files_that_cannot_be_read_fail_unless_expected(run, tmp_path):
    (tmp_path / "folder").mkdir()
    bad = {"gone": None, "folder": None, "latin": b"73.914 caf\xe9", "nul": b"73.914\0"}
    got = run(GOOD, GOOD | bad)
    assert got.code == 1
    assert [f["path"] for f in got.report["unreadable"]] == list(bad)
    assert all(f["reason"] and not f["expected"] for f in got.report["unreadable"])
    assert got.report["no_numbers"] == []
    assert all(path in got.summary for path in bad)
    named = [word for path in bad for word in ("--expect-unreadable", path)]
    assert run(GOOD, GOOD | bad, *named).code == 0
    assert run(GOOD, GOOD | bad, *named[2:]).code == 1


def test_expecting_a_file_excuses_no_other_file(run, tmp_path):
    (tmp_path / "sub" / "child").mkdir(parents=True)
    os.symlink("sub/child", "via")
    os.symlink("blank", "link")
    (tmp_path / "blank").write_text("")
    # via/../blank is sub/blank. absent/../blank is nothing at all.
    got = run(GOOD, GOOD | {"via/../blank": ""}, "--expect-no-numbers", "blank")
    assert got.code == 1 and not got.report["no_numbers"][0]["expected"]
    for listed, named, code in [
        ("via/../gone", "gone", 1), ("via/../gone", "sub/gone", 0), ("absent/../blank", "blank", 1),
    ]:
        assert run(GOOD, GOOD | {listed: None}, "--expect-unreadable", named).code == code
    assert run(GOOD, GOOD | {"link": None}, "--expect-no-numbers", "blank").code == 0


@pytest.mark.parametrize("start", [b"", b"\xef\xbb\xbf", b"\r\n "])
def test_a_pdf_is_unreadable_even_when_it_is_plain_text(run, start):
    got = run({"s": "6285"}, {"t.pdf": start + b"%PDF-1.4\n<< /MediaBox [0 0 6285 765] >>\n"})
    assert got.code == 1 and got.report["hits"] == []
    assert [(f["path"], f["reason"]) for f in got.report["unreadable"]] == [("t.pdf", "A PDF, not text")]
    assert run({"s": "6285"}, {"t.md": "a %PDF-1.4 header, then 6285"}).code == 0


def test_expecting_no_numbers_does_not_excuse_a_missing_file(run):
    assert run(GOOD, GOOD | {"gone": None}, "--expect-no-numbers", "gone").code == 1


def test_a_data_file_passed_as_a_list_leaks_nothing(run):
    # The fixture checks what every run prints. The last row happens to name a folder.
    os.mkdir("482")
    rows = ["rate,73.914", "82,417 dollars", "\uff14\uff18\uff12", "\u0664\u0668\u0662", "7\u00bd", "\u2167",
            "\u56db\u516b", "482"]
    got = run(dict.fromkeys(rows) | {"4066," * 2000: None}, GOOD)
    assert got.code == 1
    assert [(f["list_line"], f["path"]) for f in got.report["unreadable"]][:-1] == list(enumerate(
        ["rate,##.###", "##,### dollars", "###", "###", "##", "#", "##", "###"], 1))


def test_a_listed_file_s_own_name_is_masked_too(run):
    got = run({"rates-2047.csv": "73.914"}, {"notes-6285.md": "73.914", "4066.md": ""})
    assert [f["path"] for f in got.report["sources"] + got.report["targets"]] == [
        "rates-####.csv", "notes-####.md", "####.md"]


@pytest.mark.parametrize("body", [None, "", "\n\n"])
def test_a_missing_or_empty_list_stops_the_run(tmp_path, monkeypatch, capsys, body):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "ok").write_text("73.914")
    (tmp_path / "targets").write_text("ok\n")
    if body is not None:
        (tmp_path / "sources").write_text(body)
    with pytest.raises(SystemExit) as stop:
        scan_values.main(["sources", "targets", "--report", "r.json"])
    assert stop.value.code == 2 and "sources" in capsys.readouterr().err


def test_the_report_never_replaces_an_input(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "ok").write_text("73.914")
    (tmp_path / "list").write_text("ok\n")
    os.link("ok", "hard")
    os.symlink("ok", "soft")
    reports = ["ok", "./list", "nowhere/r.json", "hard", "soft"]
    if os.path.exists("OK"):  # this disk ignores capitals
        reports += ["OK", "LIST"]
    for report in reports:
        with pytest.raises(SystemExit) as stop:
            scan_values.main(["list", "list", "--report", report])
        assert stop.value.code == 2
    assert (tmp_path / "ok").read_text() == "73.914"
    assert (tmp_path / "list").read_text() == "ok\n"


def test_the_report_never_lands_on_a_listed_path_that_is_missing(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "list").write_text("gone\n")
    with pytest.raises(SystemExit) as stop:
        scan_values.main(["list", "list", "--report", "./gone"])
    assert stop.value.code == 2 and not (tmp_path / "gone").exists()


def test_the_summary_in_full(run):
    got = run({"s.md": "73.914", "words": "none"}, {"t.md": "73.914\n74\n73.9", "t8.md": "74", "t9.md": "5", "gone": None})
    assert got.summary == """\
Source files: 2, holding 1 numbers, of which 1 were searched for
Target files: 4, holding 5 numbers
Hits: 4 (2 listed for a person to judge, 2 only counted)

  listed  counted  by kind
       1        0  full precision
       1        2  rounded

  listed  counted  by target
       2        1  line 1: t.md
       0        1  line 2: t#.md

Gave no numbers:
  sources line 2: words

Couldn't be read:
  targets line 4: gone (No such file or directory)
"""


def test_run_from_the_command_line(tmp_path):
    (tmp_path / "s.csv").write_text("rate,73.914\n")
    (tmp_path / "t.md").write_text("about 73.9 percent of revenue\n")
    (tmp_path / "sources").write_text("s.csv\n")
    (tmp_path / "targets").write_text("t.md\nmissing-4066.md\n")
    command = [sys.executable, scan_values.__file__, "sources", "targets", "--report", "r.json"]
    done = subprocess.run(command, cwd=tmp_path, capture_output=True, text=True)
    assert done.returncode == 1 and done.stderr == ""
    assert_prints_no_number(done.stdout, json.loads((tmp_path / "r.json").read_text()))


def test_junk_never_stops_the_run_or_leaks(run):
    pick = random.Random(20)
    alphabet = "0123456789" * 3 + "..,,__--eE%$kM bn\n\"\"''\\\\&;#ux\u00a0\u2009\u2013\uff19"
    for name in ("j.md", "j.csv", "j.json", "j.py"):
        for _ in range(60):
            junk = "".join(pick.choices(alphabet, k=120))
            got = run({"s": "73.914 percent"}, {name: junk}, "--expect-no-numbers", name)
            assert got.code == 0


@pytest.mark.parametrize("lead", ["1", "x1", "1e-1,234", "1e-1"])
@pytest.mark.parametrize("end", ["9", "\uff19", "", ",567", "\u2009567"])
def test_a_long_run_of_groups_takes_no_time_with_the_square_of_its_length(lead, end):
    for mark in "\u00a0,":
        start = time.perf_counter()
        scan_values.read_numbers(lead + f"{mark}234" * 20_000 + end, ".md")
        assert time.perf_counter() - start < 3


def test_long_runs_finish_quickly(run):
    bodies = ["1" * 200_000, "1," * 100_000, "1.1" * 70_000, '"1,' * 70_000, "1a_" * 70_000,
              "1<a " * 50_000, "1,234" * 40_000, "x1,234" * 40_000, "1_" * 100_000, "1x,234" * 40_000,
              "1e-" * 70_000, "1.234" * 40_000 + ",", "cost " + "\n" * 200_000 + "1", "per " * 50_000,
              "2047 " * 40_000, "$" + " " * 200_000 + "2047", "2047" + " " * 200_000 + "$",
               "1<a>" * 50_000, "1 " + "<a>" * 70_000, '1, "' * 50_000, '1 "' * 70_000,
              "1e-1,234" * 25_000, "1,234e-" * 30_000, "1e-" + "1" * 200_000, "x1e-1" + ",234" * 50_000,
              "1e-1" + ",234" * 50_000 + "5", "x1\u00a0234" * 40_000, "x1\u00a0234,567" * 20_000,
              "x1" + "\u00a0234" * 50_000 + ",567", "1,23\uff14" * 40_000,
              "1e-1,234" * 25_000 + "x", "1e-" + "1,234" * 40_000, "1.5e-05.3" * 20_000]
    for name in ("j.md", "j.csv", "j.json", "j.py"):
        for body in bodies:
            run(GOOD, {name: body}, "--expect-no-numbers", name)
