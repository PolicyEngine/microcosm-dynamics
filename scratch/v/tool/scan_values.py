#!/usr/bin/env python3
"""Find numbers from source files that turn up in target files, without printing any of them."""

import argparse
import bisect
import collections
import hashlib
import json
import os
import re
import sys
from typing import NamedTuple

NEAR = 2  # a hit within this many lines of a financing word is always listed
FINANCING = re.compile(
    r"(?<![a-z])(?:financ|revenue|payroll|contribut|(?:in)?solven|deficit|shortfall|surplus"
    r"|actuarial|reserve|deplet|exhaust|(?:cost|income)[\s_-]+rate"
    r"|(?:un|under)?fund(?:s|ed|ing)?(?![a-z])"
    r"|tax(?:es|ed|able|ation|ing|payers?)?(?![a-z]))",
    re.I,
)
CAMEL = re.compile(r"(?<=[a-z])(?=[A-Z])")  # totalRevenue is two words
YEARS = range(1900, 2101)  # a bare whole number in this range looks like a year
MAX_DIGITS = 100
PERCENT = re.compile(r"%|percent(?!ile)|(?<![a-z])per[\s_-]+cent(?:um|s)?(?![a-z])|pct", re.I)
# Spaces, closing marks and tags that can stand between a number and its unit.
GAP = r"(?:[\s\u00a0\u2007\u2009\u202f*_`~$})]|\\[,;: ]|</?[A-Za-z][^<>]*+>)*+"
# A percent sign after a number, or a currency sign on either side, means it's no year. Only
# these can stand between, so the sign is on the same line and in the same cell. A sign
# between two numbers belongs to the second, as in "2047 $5", unless it touches the first.
CURRENCY, BETWEEN = "$£€¥", " \u00a0\u2007\u2009\u202f()*_+\u2212\u2013-"
SIGN_AFTER = re.compile(
    rf"{GAP}-?\\?(?:{PERCENT.pattern})"
    rf"|[)*_]*[{CURRENCY}]|[{BETWEEN}]*+[{CURRENCY}](?![{BETWEEN}]*+\.?[0-9])", re.I)
SCALE = {"thousand": 3, "k": 3, "million": 6, "mn": 6, "m": 6}
SCALE |= {"billion": 9, "bn": 9, "b": 9, "trillion": 12, "tn": 12, "t": 12}

# In 12,345,678 the commas group one number: one to three digits, then threes.
LEAD = "|".join(rf"(?<=(?<!\d)(?<!\d[.,])(?!0)\d{{{n}}})" for n in (1, 2, 3))
MARK = r"[,\u00a0\u2007\u2009\u202f]"
GROUP = rf"(?:{LEAD}) (?P<comma>{MARK})\d{{3}} (?:(?P=comma)\d{{3}})*+ (?!(?P=comma)?\d)"
# One number never mixes a space mark and a comma: 3\u00a0482,913 is 3 and 482,913.
GROUPS = rf"{GROUP} (?!(?=,){GROUP.replace("comma", "commas")})"
# More than six groups after the first are separate numbers.
LONG = re.compile(rf"\d{{1,3}}(?:{LEAD})(?P<mark>{MARK})\d{{3}}(?:(?P=mark)\d{{3}}){{6,}}+")
MINUS, DASH = r"[+\u2212\u2013-]", r"[\u2212\u2013-]"
# In 81.2e-73.9 and 4,213e-4,350 the e may be a footnote and the dash a range. Such a number is
# read both ways: with the exponent (maybe), and what follows the dash with and without its start.
RANGE = rf"{DASH}(?!0\d)\d++(?:\.\d|(?=,){GROUPS})"
START = re.compile(rf"(?:(?<=\d[eE]{DASH})|(?<=\d\.[eE]{DASH}))\d{{1,3}},")
WORD = r"[A-Za-z_\d]"
# The first branch reads a number. The second matches the whole of what isn't one, with every
# digit that a comma, a point or an exponent joins to it, so that no search starts inside it.
# Both take digits from any script (\d). read_numbers drops a number with one from another script.
NUMBER = re.compile(
    rf"""
    (?<!\d\.) (?![0-9]+\.\d+\.\d)                              # not 3.14.7
    (?: (?P<whole>[0-9]++ (?:(?:_[0-9]+)++ | {GROUPS})?+)
        (?P<part>\.[0-9]*+)?+
      | (?<![A-Za-z\d.])(?P<point>\.[0-9]++) )                 # .123
    (?:[eE](?!{RANGE.replace("comma", "after")})(?P<power>{MINUS}?\d{{1,3}}))?+
    (?=[eE](?P<maybe>{MINUS}[0-9]{{1,3}})(?!\d) | )
    (?= {GAP}-?(?P<word>(?ai:thousand|million|billion|trillion|[mbt]n))
        (?ai:s?)(?![A-Za-z])
      | (?P<letter>[kKmMbBtT])(?![A-Za-z]) | )
    (?![A-Za-z]*_*\d|[A-Za-z]*_+[A-Za-z])                      # not 12ab3 or 12_a
  | (?:(?=[A-Za-z\d]) | (?<![A-Za-z\d.])\.(?=[0-9])) {WORD}*+   # FY12, 0x12, .12_3
    (?: (?: (?:(?<=\d[eE])|(?<=\d\.[eE]))(?!{RANGE.replace("comma", "then")}){MINUS}(?=\d)  # 1e-2345
          | (?<=\.\d{{3}}\.\d{{3}}),(?=\d)                      # 1.234.567,8
          | {GROUPS.replace("comma", "mark")}                    # FY12,345
            (?:(?<=,\d{{3}}) | (?!{MARK}\d{{3}}(?!\d))) ) {WORD}*+ )*+  # not Q3\u00a0482,913
    """,
    re.X,
)
OTHER_DIGIT = re.compile(r"[^\D0-9]")

# In these files a comma outside quotes (and outside a Python comment) separates numbers.
# Everywhere else 12,345 is one number. A CSV quote after a letter or digit, as in 5",
# opens nothing.
QUOTED = dict.fromkeys((".json", ".jsonl", ".ndjson", ".geojson", ".ipynb"), r'"(?:[^"\\]|\\.)*"')
QUOTED[".csv"] = r'(?:(?m:^)|[,;\t]) *"(?:[^"]|"")*"|(?<!\w)"[^"\n]*"'
QUOTED[".py"] = (
    r'#[^\n]*|"""(?s:[^\\]|\\.)*?"""' r"|'''(?s:[^\\]|\\.)*?'''"
    r'|"(?:[^"\\\n]|(?s:\\.))*"' r"|'(?:[^'\\\n]|(?s:\\.))*'"
)
# String escapes and HTML entities, whose own digits and letters aren't text.
ESCAPE = re.compile(
    r"\\(?:u[0-9a-fA-F]{4}|x[0-9a-fA-F]{2}|[abfnrtv])"
    r"|&(?:\#[0-9]+|\#[xX][0-9a-fA-F]+|[A-Za-z]+);"
)


def blank(text):
    """The text with spaces in place of its escapes, so that every position stays the same."""
    return ESCAPE.sub(lambda m: " " * len(m[0]), text)


class Number(NamedTuple):
    """One number in one file. A reading is its digits and a power of ten."""

    line: int
    column: int
    readings: list  # as printed, then the other values it may have
    year: bool
    near: bool


def value(digits, power):
    """One key per value: 12.30, 12.3 and 1.23e1 all give ("123", -1)."""
    bare = digits.rstrip("0")
    return bare, power + len(digits) - len(bare)


def find_numbers(plain):
    """Every match of NUMBER. In 7.3914e-10,851 the 851 is one too, after 10,851."""
    for m in NUMBER.finditer(plain):
        yield m
        if start := START.match(plain, m.start()):
            for rest in NUMBER.finditer(plain, start.end()):
                if rest.start() >= m.end():
                    break
                yield rest


def read_numbers(text, suffix):
    """Every number in the text."""
    starts = [0] + [m.end() for m in re.finditer("\n", text)]
    near, plain = set(), blank(text)
    # Twice, because an escape can hide a word ("\nrevenue") or start one ("\revenue").
    for version in (text, plain):
        words = CAMEL.sub(" ", version)
        ends = [m.start() for m in re.finditer("\n", words)]
        for m in FINANCING.finditer(words):
            first, last = (bisect.bisect_left(ends, place) + 1 for place in m.span())
            near.update(range(first - NEAR, last + NEAR + 1))
    if suffix in QUOTED:
        plain = re.sub(QUOTED[suffix] + "|,", lambda m: "|" if m[0] == "," else m[0], plain)
    plain = LONG.sub(lambda m: re.sub(MARK, "|", m[0]), plain)
    numbers, end = [], 0
    for m in find_numbers(plain):
        before, end = plain[end:m.start()], m.end()
        whole = re.sub(r"[^0-9]", "", m["whole"] or "")
        part = (m["part"] or m["point"] or "").removeprefix(".")
        if not 0 < len(whole + part) <= MAX_DIGITS or OTHER_DIGIT.search(m[0]):
            continue
        scale = m["word"] or m["letter"]
        powers = [m["power"] or "0"] + [m["maybe"]] * bool(m["maybe"] and not m["power"])
        digits = (whole + part).lstrip("0")
        readings = [(digits, int(re.sub(DASH, "-", power)) - len(part)) for power in powers]
        if before.endswith(".") and not (part or m["comma"]):  # No.123 and ....123 may be 0.123
            readings += [(digits, power - len(whole)) for digits, power in readings]
        if scale:
            readings += [(digits, power + SCALE[scale.lower()]) for digits, power in readings]
        year = (
            len(whole) == 4 and int(whole) in YEARS
            and whole == m["whole"] and not (part or m["power"] or m["maybe"] or scale)
            and not before.rstrip(BETWEEN).endswith(tuple(CURRENCY))
            and not SIGN_AFTER.match(plain, end)
        )
        line = bisect.bisect_right(starts, m.start())
        numbers.append(Number(line, m.start() - starts[line - 1] + 1, readings, year, line in near))
    return numbers


def rounded(digits, kept):
    """The digits rounded to the first `kept`. A tie rounds both ways."""
    head, rest = digits[:kept], digits[kept:]
    tie = "5".ljust(len(rest), "0")
    down = [head] if rest <= tie else []
    up = [str(int(head) + 1)] if rest and rest >= tie else []
    return down + up


def copies(number, percent):
    """Every value that counts as a copy: value -> (digits kept, kind of match)."""
    shifts = {"": 0, ", times a thousand": 3, ", divided by a thousand": -3}
    if percent:
        shifts[", percent as fraction"] = -2
    found = {}
    for name, shift in shifts.items():
        for digits, power in number.readings:
            fewest = min(len(digits), 2)
            for kept in range(len(digits), fewest - 1, -1):
                kind = "full precision" if kept == len(digits) else "rounded"
                for head in rounded(digits, kept):
                    key = value(head, power + len(digits) - kept + shift)
                    found.setdefault(key, (kept, kind + name))
    return found


def find_hits(sources, targets):
    """Yield (source file, number, target file, number, kind, digits it rests on)."""
    index = collections.defaultdict(list)
    searched = [(f, n) for f in sources for n in f["searched"]]
    for i, (source, number) in enumerate(searched):
        for key, (kept, kind) in copies(number, source["percent"]).items():
            index[key].append((i, kept, kind))
    for target in targets:
        for number in target["searched"]:
            best = {}
            for digits, power in number.readings if number.readings[0][0] else ():
                for i, kept, kind in index.get(value(digits, power), ()):
                    # On a tie, the kind with no shift is the plainer account.
                    rank = min(kept, len(digits)), "," not in kind, kind
                    best[i] = max(rank, best.get(i, rank))
            for i, (rests_on, _, kind) in sorted(best.items()):
                source, found = searched[i]
                yield source, found, target, number, kind, rests_on


def read_file(path):
    """The file's SHA-256, its text, and the reason if it couldn't be read."""
    try:
        with open(path, "rb") as file:
            data = file.read()
    except OSError as error:
        return None, None, error.strerror
    digest = hashlib.sha256(data).hexdigest()
    if data[:1024].lstrip(b"\xef\xbb\xbf \t\r\n").startswith(b"%PDF-"):
        return digest, None, "A PDF, not text"
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return digest, None, "Not UTF-8 text"
    if "\0" in text:
        return digest, None, "Not text: it holds a zero byte"
    return digest, text.replace("\r\n", "\n").replace("\r", "\n"), None


def read_list(path, stop):
    """The paths a list file names, each with its line."""
    _, text, reason = read_file(path)
    if reason:
        stop(f"can't read the list {path}: {reason}")
    paths = {}
    for line, listed in enumerate(text.split("\n"), 1):
        if listed.strip():
            paths.setdefault(listed, line)
    if not paths:
        stop(f"the list {path} names no files")
    return paths


def same_file(a, b):
    """True if two paths name one file, even through links or other capitals."""
    found = os.path.exists(a), os.path.exists(b)
    if all(found):
        return os.path.samefile(a, b)
    return not any(found) and os.path.realpath(a) == os.path.realpath(b)


def load(role, paths, fewest, args):
    """Read every listed file. `searched` holds the numbers long enough to use."""
    files = []
    for path, line in paths.items():
        digest, text, reason = read_file(path)
        numbers = [] if reason else read_numbers(text, os.path.splitext(path)[1].lower())
        searched = [n for n in numbers if len(n.readings[0][0]) >= fewest]
        named = args.expect_unreadable if reason else args.expect_no_numbers
        files.append({
            # Any line may be a row of data, if someone passes a data file as a list.
            "path": "".join("#" if c.isnumeric() else c for c in path),
            "sha256": digest, "numbers_read": len(numbers), "numbers_searched": len(searched),
            "list": role, "list_line": line, "reason": reason, "searched": searched,
            "expected": any(same_file(path, name) for name in named),
            "percent": bool(PERCENT.search(blank(text or ""))),
        })
    return files


def build_report(sources, targets, list_all):
    zero = {"listed": 0, "counted_only": 0}
    total, by_kind, hits = zero.copy(), collections.defaultdict(zero.copy), []
    by_target = {f["list_line"]: {"list_line": f["list_line"], "path": f["path"]} | zero
                 for f in targets if not f["reason"]}
    for source, a, target, b, kind, digits in find_hits(sources, targets):
        listed = list_all or b.near or (digits >= 3 and not b.year)
        for counts in (total, by_kind[kind], by_target[target["list_line"]]):
            counts["listed" if listed else "counted_only"] += 1
        if listed:
            hits.append({
                "source": source["path"], "source_list_line": source["list_line"],
                "source_line": a.line, "source_column": a.column,
                "target": target["path"], "target_list_line": target["list_line"],
                "target_line": b.line, "target_column": b.column, "kind": kind,
            })

    def pick(files, *names):
        return [{name: f[name] for name in names} for f in files]

    entry = "list_line", "path", "sha256", "numbers_read"
    problem = "list", "list_line", "path", "expected"
    empty = [f for f in sources + targets if not f["reason"] and not f["searched"]]
    unreadable = [f for f in sources + targets if f["reason"]]
    return {
        "sources": pick(sources, *entry, "numbers_searched"),
        "targets": pick(targets, *entry),
        "hits": hits,
        "counts": total | {
            "by_kind": dict(sorted(by_kind.items())), "by_target": list(by_target.values())},
        "no_numbers": pick(empty, *problem),
        "unreadable": pick(unreadable, *problem, "reason"),
    }


def summarize(report):
    counts, sources, targets = report["counts"], report["sources"], report["targets"]
    listed, only = counts["listed"], counts["counted_only"]
    yield (f"Source files: {len(sources)}, holding {sum(f['numbers_read'] for f in sources)} "
           f"numbers, of which {sum(f['numbers_searched'] for f in sources)} were searched for")
    yield f"Target files: {len(targets)}, holding {sum(f['numbers_read'] for f in targets)} numbers"
    yield f"Hits: {listed + only} ({listed} listed for a person to judge, {only} only counted)"
    by_target = [(f"line {c['list_line']}: {c['path']}", c) for c in counts["by_target"]]
    for name, rows in ("kind", counts["by_kind"].items()), ("target", by_target):
        rows = [(key, c) for key, c in rows if c["listed"] or c["counted_only"]]
        if rows:
            yield f"\n{'listed':>8} {'counted':>8}  by {name}"
        for key, c in rows:
            yield f"{c['listed']:>8} {c['counted_only']:>8}  {key}"
    for title, name in (("Gave no numbers", "no_numbers"), ("Couldn't be read", "unreadable")):
        if report[name]:
            yield f"\n{title}:"
        for f in report[name]:
            why = f" ({f['reason']})" if "reason" in f else ""
            mark = " [expected]" if f["expected"] else ""
            yield f"  {f['list']} line {f['list_line']}: {f['path']}{why}{mark}"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    add = parser.add_argument
    add("sources", help="list of files whose numbers must not appear, one path per line")
    add("targets", help="list of files to search, one path per line")
    add("--report", required=True, metavar="FILE", help="where to write the JSON report")
    add("--list-all", action="store_true", help="list every hit, not only those the rule picks")
    add("--min-digits", type=int, default=2, metavar="N",
        help="fewest significant digits a source number needs (default 2)")
    for name, what in ("no-numbers", "give no numbers"), ("unreadable", "be unreadable"):
        add(f"--expect-{name}", action="append", default=[], metavar="PATH",
            help=f"a listed file that may {what} (repeatable)")
    args, stop = parser.parse_args(argv), parser.error
    if args.min_digits < 1:
        stop("--min-digits must be at least 1")
    source_paths, target_paths = read_list(args.sources, stop), read_list(args.targets, stop)
    inputs = (args.sources, args.targets, *source_paths, *target_paths)
    if any(same_file(args.report, path) for path in inputs):
        stop("--report names one of the input files")
    sources = load("sources", source_paths, args.min_digits, args)
    targets = load("targets", target_paths, 0, args)
    settings = {"min_digits": args.min_digits, "list_all": args.list_all}
    report = {"settings": settings} | build_report(sources, targets, args.list_all)
    try:
        with open(args.report, "w", encoding="utf-8") as out:
            json.dump(report, out, indent=1)
    except OSError as error:
        stop(f"can't write the report {args.report}: {error.strerror}")
    print("\n".join(summarize(report)))
    return int(any(not f["expected"] for f in report["no_numbers"] + report["unreadable"]))


if __name__ == "__main__":
    sys.exit(main())
