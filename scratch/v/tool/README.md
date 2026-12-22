# Find copied numbers

`scan_values.py` reads every number in one set of files (the sources) and looks for each of them in another set (the targets). Use it before you hand someone a set of files that mustn't contain certain published numbers. It finds each place where a target holds one of those numbers, or the same number rounded, written as a fraction or moved by a thousand. A person then decides whether each one is a copy.

It never prints a number it read. The report says where each one is instead.

It needs Python 3.14 and nothing else. Every number on this page is invented.

## How to run it

Write two list files, one path per line. Paths are relative to the folder you run it from.

```
python3.14 scan_values.py sources.txt targets.txt --report report.json
```

| Option | What it does |
|---|---|
| `--report FILE` | Where to write the JSON report. Required. It replaces an older report, but never one of the input files, even when a link or different capitals make the name look new. |
| `--list-all` | Lists every hit, not only the ones the rule below picks. |
| `--min-digits N` | Searches only for source numbers with at least N significant digits. The default is 2, so a source number like 7 or 0.05 isn't searched for unless you pass 1. |
| `--expect-no-numbers PATH` | This listed file may hold no numbers. Repeat it for each file. A path excuses only the file it leads to, links included. |
| `--expect-unreadable PATH` | This listed file may be unreadable. The same rules apply. |

| Exit code | Meaning |
|---|---|
| 0 | Every file was read and gave numbers, or was named as expected. **There may still be hits.** |
| 1 | A file gave no numbers or couldn't be read, and wasn't named as expected. The report is still written. |
| 2 | No report was written: a wrong option, a missing or empty list, or a report path it can't write to. |

A source also counts as giving no numbers when none of its numbers has enough digits to search for.

## What it writes

A short summary goes to the screen:

```
Source files: 1, holding 6 numbers, of which 6 were searched for
Target files: 2, holding 4 numbers
Hits: 3 (2 listed for a person to judge, 1 only counted)

  listed  counted  by kind
       0        1  full precision
       1        0  full precision, percent as fraction
       1        0  rounded

  listed  counted  by target
       1        1  line 1: handover/notes.md
       1        0  line 2: handover/model.py
```

The JSON report holds:

- `settings`: the two options that change the result.
- `sources` and `targets`: each file's path, SHA-256, `numbers_read` and `list_line`, the line of the list that names it. Sources also have `numbers_searched`.
- `hits`: each listed hit's source file, line and column, target file, line and column, and kind of match. `source_list_line` and `target_list_line` say which files they are.
- `counts`: how many hits were listed and how many only counted, in total, by kind and by target.
- `no_numbers` and `unreadable`: the files that need another look, each with the list and line that names it.

One source number matching one target number is one hit. A number that appears 40 times in the sources and 50 times in the targets makes 2,000 hits.

**Every path from a list is shown with `#` for each digit or other number sign, in any script.** That way nothing leaks if someone passes a data file where a list belongs. Two files can then look alike, so look the path up in your list, at the line the report gives.

Line and column numbers, counts, hashes and the `--min-digits` setting can happen to have the same digits as a number in a file. An error message repeats the file names and options you typed.

## What counts as a match

Numbers are compared by value, so 12.3, 12.30 and 1.23e1 are the same. Signs are ignored. A target number matches a source number when it equals one of these:

| Kind | Source 48.613 matches |
|---|---|
| `full precision` | 48.613 |
| `rounded`, to any length that keeps two or more significant digits | 48.61, 48.6, 49 |
| `percent as fraction`, if the source file mentions percents | 0.48613, and its roundings |
| `times a thousand` | 48,613, and its roundings |
| `divided by a thousand` | 0.048613, and its roundings |

- The last three are labelled with `full precision` or `rounded` as well. They don't combine with each other.
- A number exactly halfway matches both ways: 73.25 matches 73.3 and 73.2.
- Zeros at the end count as significant digits: 4,200 has four.

## Which hits are listed

A hit is listed for a person to judge if either is true:

1. The target number is within two lines of a financing word.
2. The match rests on three or more significant digits, and the target number doesn't look like a year.

Every other hit is only counted.

- **Digits a match rests on:** the digits the rounding kept or the digits the target prints, whichever is fewer. If the source says 4,213 and the target says 4,200, that's two.
- **Looks like a year:** a whole number from 1900 to 2100 with no mark between its digits and no exponent (or possible exponent, as in `2047e-10,851`), scale word, percent or currency sign.
  - The currency sign ($, £, € or ¥) can come before or after, on the same line, with only spaces, plus or minus signs, parentheses, `*` or `_` between. So `$(1987)`, `1987€` and `1987 **€**` don't look like years.
  - A sign in another CSV, Markdown or HTML cell doesn't count. Neither does one across a tab, or one written as a code, such as `&euro;` or `\u20ac`.
  - A sign between two numbers counts for the second, as in `1987 $5`. It counts for the first as well only if it touches it or its closing `)`, `*` or `_`, as in `1987$ 5`.
  - A percent sign or word counts wherever a scale word would, even on the next line or in the next HTML cell.
- **Financing words:** words that start with financ, revenue, payroll, contribut, solven, insolven, deficit, shortfall, surplus, actuarial, reserve, deplet or exhaust; fund, funds, funded and funding, also with un- or under-; tax, taxes, taxed, taxable, taxation, taxing, taxpayer and taxpayers; cost rate and income rate, even with a line end between the two words. Names such as `payroll_tax` and `totalRevenue` count. The design didn't say which words to use or how near is near, so both are our choice. To change them, edit `FINANCING` and `NEAR` at the top of the script.

A heading more than two lines above a number doesn't count as near it. In a long table headed "Revenue", a two-digit match far down the table is only counted. Use `--list-all` to see it.

## Forms it reads

Each form here and in the four tables that follow has a test with an invented number.

| Form | Example | Read as |
|---|---|---|
| whole number | `73914` | 73,914 |
| decimal | `73.914` | 73.914 |
| no zero before the point | `.73914` | 0.73914 |
| nothing after the point | `73914.` | 73,914 |
| zeros in front | `00739.14` | 739.14 |
| commas | `7,391,452.8` | 7,391,452.8 |
| underscores | `7_391_452` | 7,391,452 |
| underscores between any digits | `73_91_4` | 73,914 |
| no-break spaces | `7[U+00A0]391[U+00A0]452` | 7,391,452 |
| figure spaces | `7[U+2007]391[U+2007]452` | 7,391,452 |
| thin spaces | `7[U+2009]391[U+2009]452` | 7,391,452 |
| narrow no-break spaces | `7[U+202F]391[U+202F]452` | 7,391,452 |
| no-break space after a label, commas | `Q3[U+00A0]482,913` | 482,913 |
| no-break space, then commas | `Table 3[U+00A0]482,913` | 3, then 482,913 |
| seven groups | `7,391,452,863,274,685,196` | 7,391,452,863,274,685,196 |
| 100 digits | the longest number it reads | that number |
| exponent | `7.3914e5` | 739,140 |
| capital exponent with a plus | `7.3914E+05` | 739,140 |
| negative exponent | `7.3914e-05` | 0.000073914 |
| minus sign in the exponent | `7.3914e−5` | 0.000073914 |
| dash in the exponent | `7.3914e–5` | 0.000073914 |
| exponent after commas | `7,391.4e1` | 73,914 |
| point then exponent | `73914.e+02` | 7,391,400 |
| exponent with a zero in front, then a footnote | `7.3914e-05.3` | 0.000073914 |
| plus after a letter e, commas | `7.3914e+10,851` | 73,914,000,000, then 851 |
| exponent or range, commas | `7.3914e-10,851` | 7.3914 and 7.3914 × 10^−10, then 10,851 and 851 |
| exponent or range, a point | `7.3914e-5.3` | 7.3914 and 0.000073914, then 5.3 |
| hyphen minus | `-73.914` | 73.914 |
| minus sign | `−73.914` | 73.914 |
| dash as minus | `–73.914` | 73.914 |
| plus | `+73.914` | 73.914 |
| negative in parentheses | `(73.914)` | 73.914 |
| dollars | `$73,914` | 73,914 |
| dollars, spaced | `$ 73,914` | 73,914 |
| US dollars | `US$73,914` | 73,914 |
| pounds | `£73,914` | 73,914 |
| euros | `€73,914` | 73,914 |
| currency code after | `73,914 USD` | 73,914 |
| thousand | `73.914 thousand` | 73.914 and 73,914 |
| million | `73.914 million` | 73.914 and 73,914,000 |
| billion | `$73.914 billion` | 73.914 and 73,914,000,000 |
| trillion | `$7.3914 Trillion` | 7.3914 and 7,391,400,000,000 |
| hyphen and scale word | `$73.914-million` | 73.914 and 73,914,000 |
| scale word on the next line | `73.914` then `million` | 73.914 and 73,914,000 |
| scale word plural | `73.914 millions` | 73.914 and 73,914,000 |
| mn | `73.914 mn` | 73.914 and 73,914,000 |
| bn | `£73.914bn` | 73.914 and 73,914,000,000 |
| tn | `7.3914tn` | 7.3914 and 7,391,400,000,000 |
| k | `73.914k` | 73.914 and 73,914 |
| M | `$73.914M` | 73.914 and 73,914,000 |
| m | `£73.914m` | 73.914 and 73,914,000 |
| B | `$73.914B` | 73.914 and 73,914,000,000 |
| T | `$7.3914T` | 7.3914 and 7,391,400,000,000 |
| letter footnote | `73.914a` | 73.914 |
| star footnote | `73.914*` | 73.914 |
| superscript footnote | `73.914²` | 73.914 |
| bracket footnote | `73.914[2]` | 73.914, then 2 |
| footnote number and slash | `73.914 2/` | 73.914, then 2 |
| footnote mark before | `*73.914` | 73.914 |
| unit straight after | `73.914pp` | 73.914 |
| multiple | `73.914x` | 73.914 |
| per something | `73.914/hour` | 73.914 |
| decade | `73910s` | 73,910 |
| ordinal | `73914th` | 73,914 |
| range, first | `73.914-81.226` | 73.914, then 81.226 |
| range, second | `81.226–73.914` | 81.226, then 73.914 |
| range after a letter e | `81.226e–73.914` | 81.226 (also with the exponent −73), then 73.914 |
| range after a letter e, commas | `4,213e-4,350e` | 4,213 (also with the exponent −4), then 4,350 and 350 |
| slash | `81.226/73.914` | 81.226, then 73.914 |
| leader dots | `Total.....73.914` | 73.914 |
| end of a sentence | `It was 73.914.` | 73.914 |
| statute section | `section 739(b)(4)` | 739, then 4 |
| date, compact | `73910614` | 73,910,614 |
| color code, digits only | `#739146` | 739,146 |
| code argument | `Decimal('73.914')` | 73.914 |
| HTML space as a decimal code | `73.914&#160;million` | 73.914 and 73,914,000 |
| HTML space as a hex code | `73.914&#xA0;million` | 73.914 and 73,914,000 |
| bold, then a scale word | `**$73.914** million` | 73.914 and 73,914,000 |
| italic, then a scale word | `_73.914_ million` | 73.914 and 73,914,000 |
| code, then a scale word | `` `73.914` million `` | 73.914 and 73,914,000 |
| scale word in bold | `73.914 **million**` | 73.914 and 73,914,000 |
| HTML tag, then a scale word | `<b>73.914</b> million` | 73.914 and 73,914,000 |
| scale word in the next HTML cell | `<td>73.914</td><td id="u81">million</td>` | 73.914 and 73,914,000 |
| parentheses, then a scale word | `$(73.914) million` | 73.914 and 73,914,000 |
| TeX space, then a scale word | `73.914~million` | 73.914 and 73,914,000 |
| TeX thin space, then a scale word | `73.914\,million` | 73.914 and 73,914,000 |
| TeX number, then a scale word | `\num{73.914} million` | 73.914 and 73,914,000 |
| TeX math, then a scale word | `$73.914$ million` | 73.914 and 73,914,000 |
| tab-separated | `81[tab]73.914[tab]82` | 81, 73.914 and 82 |
| Markdown table | `\| rate \| 73.914 \|` | 73.914 |
| Markdown bold | `**73.914**` | 73.914 |
| Markdown bold, underscores | `__73.914__` | 73.914 |
| Markdown italic, underscores | `_73.914_` | 73.914 |
| Markdown italic, no zero | `_.73914_` | 0.73914 |
| Markdown code | `` `73.914` `` | 73.914 |
| TeX number | `\num{73.914}` | 73.914 |
| HTML cell | `<td>73.914</td>` | 73.914 |
| HTML superscript footnote | `73.914<sup>2</sup>` | 73.914, then 2 |
| HTML minus | `&minus;73.914` | 73.914 |
| HTML space before a scale word | `73.914&nbsp;million` | 73.914 and 73,914,000 |

- A number with a scale word is tried both ways, as printed and scaled. So `73.914m` meaning meters is also tried as 73,914,000.
- A whole number straight after a point is tried both ways. So `No.739` and `Total.....739` are tried as 739 and as 0.739.
- Only spaces, line ends, a hyphen, HTML tags and the marks `*`, `_`, `` ` ``, `~`, `$`, `)`, `}`, `\,`, `\:`, `\;` and `\ ` can stand between a number and its scale word.
- After a letter `e`, a hyphen, dash or minus sign usually starts an exponent. If the number that follows has a point and digits, or commas between its thousands, the `e` may be a footnote and the sign a range, so the text is read both ways. The cost is a few extra numbers that may match by chance.
- It's always an exponent after a plus sign, or when what follows starts with 0 and another digit, as in `7.3914e-05.3`. So `81.226e+73.914` is read as 81.226 × 10^73, and neither 81.226 nor 73.914 is found.
- A range such as `482e–517` still looks like an exponent only, and so does one with space marks between the thousands.
- A date such as 1987-06-14 is read as three numbers, and a time such as 10:30 as two.
- It reads numbers wherever they are: headings, comments, links, page numbers, HTML attributes and code.
- In a string, an escape such as `\n`, `\t` or `\u2212` just before a number is skipped.

### Commas between digits

In 851,739 the comma may group one number or separate two. The file's extension decides. In `.csv`, `.json`, `.jsonl`, `.ndjson`, `.geojson`, `.ipynb` and `.py` files, a comma outside quotes separates two numbers. Everywhere else, 851,739 is one number.

| Where | File | Example | Read as |
|---|---|---|---|
| CSV cells | `.csv` | `a,851,739,b` | 851 and 739 |
| CSV first cells | `.csv` | `851,739` | 851 and 739 |
| CSV quoted cell | `.csv` | `a,"851,739",b` | 851,739 |
| CSV doubled quote | `.csv` | `a,"5"" 851,739",b` | 5 and 851,739 |
| CSV quote after a space | `.csv` | `a, "851,739"` | 851,739 |
| CSV quote after a semicolon | `.csv` | `a;"851,739"` | 851,739 |
| CSV quote inside a cell | `.csv` | `about "851,739",b` | 851,739 |
| CSV cell over two lines | `.csv` | `a; "about` then `851,739"` | 851,739 |
| CSV inch marks | `.csv` | `5" pipe,851,739,or 8" pipe` | 5, 851, 739 and 8 |
| JSON list | `.json` | `[851,739]` | 851 and 739 |
| JSON string | `.json` | `{"a\"b": "851,739"}` | 851,739 |
| JSON lines | `.jsonl` | `[851,739]` on each line | 851 and 739 |
| notebook data | `.ipynb` | `{"data": [851,739]}` | 851 and 739 |
| notebook code | `.ipynb` | `{"source": ["x = [851,739]"]}` | 851,739 |
| Python tuple | `.py` | `x = (851,739)` | 851 and 739 |
| Python string | `.py` | `x = 'about 851,739'` | 851,739 |
| Python string over two lines | `.py` | `x = 'about \` then `851,739'` | 851,739 |
| Python docstring | `.py` | `"""It's 851,739"""` | 851,739 |
| Python comment | `.py` | `x = 1  # it's 851,739` | 1 and 851,739 |
| text | `.txt` | `851,739` | 851,739 |
| HTML | `.html` | `<td>851,739</td>` | 851,739 |
| list that isn't thousands | `.md` | `851,739,26` | 851, 739 and 26 |
| list led by four digits | `.md` | `4066,851,739` | 4,066, 851 and 739 |
| list led by a zero | `.md` | `0,851,739` | 0, 851 and 739 |
| list with spaces | `.md` | `851, 739` | 851 and 739 |

- In a CSV, a quote straight after a letter or digit, such as an inch mark, doesn't open a quoted cell.
- **Lists in a notebook's code can be misread.** A notebook keeps its code, text and printed output inside JSON quotes, so a list written there without spaces is read as one number, and neither 851 nor 739 is found. A list with a space after each comma is read correctly. To be sure, save the notebook as `.py` and scan that too.
- Give files their proper extension. CSV data saved as `.txt` can be misread, and so can JSON pasted into Markdown.

### Percents

If a source file mentions percents anywhere, every number in it is also tried as a percent. A table's own cells rarely say percent; the title, heading or unit does. The cost is some extra coincidences, since `%` also turns up in web addresses and code.

| Mention | Example |
|---|---|
| percent sign | `73.914%` |
| percent sign, spaced | `73.914 %` |
| percent sign in TeX | `73.914\%` |
| percent | `73.914 percent` |
| per cent | `73.914 per cent` |
| per centum | `73.914 per centum` |
| pct | `73.914 pct` |
| percentage points | `73.914 percentage points` |
| in a table's header | `\| Rate (percent) \|` |
| in a JSON name | `{"taxRatePercent": 73.914}` |
| in a column name | `rate_pct` |
| per cent in a column name | `rate_per_cent` |
| over two lines | `73.914 per` then `cent` |
| after an escape | `"73.914\nper cent"` |
| HTML space inside | `73.914 per&nbsp;cent` |

"Percentile" doesn't count.

## Forms it doesn't read

| Form | Example | What it reads instead |
|---|---|---|
| words | `seventy-three` | nothing |
| fraction as a value | `3/8 of it` | 3 and 8 |
| fraction sign | `73½` | 73 |
| plain spaces | `7 391 452` | 7, 391 and 452 |
| apostrophes | `7'391'452` | 7, 391 and 452 |
| points as separators | `7.391.452` | nothing |
| points as separators, pieces | `7.391.452` | not 391 or 452 either |
| points as separators, decimal comma | `7.391.452,85` | nothing |
| one point, then a decimal comma | `7.391,45` | 7.391 and 45 |
| other grouping | `73,91,452` | 73, 91 and 452 |
| eight groups or more | `7,391,452,863,274,685,196,317` | 7, 391, 452, 863, 274, 685, 196 and 317 |
| decimal comma | `73,91` | 73 and 91 |
| space mark, then a decimal comma and three digits | `7[U+202F]391,452` | 7 and 391,452 |
| middle dot as the point | `73·914` | 73 and 914 |
| underscore after the point | `0.739_146` | nothing |
| no zero, underscore after the point | `.739_146` | nothing |
| TeX comma | `7{,}391{,}452` | 7, 391 and 452 |
| TeX space as separator | `73\,914` | 73 and 914 |
| HTML space as separator | `7&nbsp;391&nbsp;452` | 7, 391 and 452 |
| escaped space as separator | `7\u202f391\u202f452` | 7, 391 and 452 |
| split by a tag | `73<b>.914</b>` | 73 and 0.914 |
| version or dotted date | `73.91.4066` | nothing |
| letter straight before | `FY73914` | nothing |
| letter before a number with commas | `FY73,914` | nothing |
| no-break space after a label | `Q3[U+00A0]482.5` | nothing |
| in a name | `rate_73914` | nothing |
| in a name, after the point | `rate_73.914` | nothing |
| name before a decimal | `rate_7.3914e-05` | nothing |
| underscore then letter | `73914_rate` | nothing |
| multiplication written with x | `73914x851` | nothing |
| x after a number with commas | `73,914x8` | nothing |
| hex | `0x73914` | nothing |
| code or hash | `73914ab5c` | nothing |
| wide digits | `７３９` | nothing |
| digit from another script after a comma | `73,９14` | nothing |
| digit from another script at the end | `73,914９` | 73 |
| day or hour in a joined date and time | `2047-06-73T91:20` | 2047, 6 and 20 |
| exponent over three digits | `739e1234` | nothing |
| signed exponent over three digits | `7.3914e-1234` | nothing |
| underscore in the exponent | `7.3914e1_0` | nothing |
| escaped minus in an exponent | `7.3914e\u22125` | 7.3914 and 5 |
| other hyphens in an exponent | `7.3914e‑5` with U+2011, U+2010 or a wide minus | 7.3914 and 5 |
| range after a letter e, no point or comma | `482e–517` | 482 × 10^−517, so neither 482 nor 517 |
| more than 100 digits | 101 digits in a row | nothing |
| times ten to a power | `7.3914 × 10^5` | 7.3914, 10 and 5 |
| times ten to a power, with the letter x | `7.3914x10^5` | 5 |
| footnote number straight after | `73.914` with footnote 8, as `73.9148` | 73.9148 |
| footnote number after a full stop | `It was 73.914.2` | nothing |
| list with no spaces, in text | `851,739` | 851,739 |
| hundred | `73.914 hundred` | 73.914 |
| M or other letter after a space | `73.914 M` | 73.914 |
| scale word shared by a range | `73.914 to 81.226 million` | 73.914 as printed only |
| scale word after a footnote | `73.914[2] million` | 73.914 as printed only, then 2 |
| word that starts like a scale word | `73.914 millionaires` | 73.914 |
| unit that starts like a scale letter | `73.914mm` | 73.914 |
| header in millions | `(in millions)` above `73.914` | 73.914 |
| percent sign as an HTML code | `73.914&#37;` | 73.914, not as a percent |
| percent sign as an escape | `73.914\u0025` | 73.914, not as a percent |
| per hundred | `73.914 per 100` | 73.914 and 100, not as a percent |

**Where the table says "nothing", the number is dropped whole.** So is every digit that a comma, a no-break, figure or thin space, a point or an exponent joins to it. `FY26,851` gives nothing, because 26,851 could be one number, while `FY26, 851` and `FY2023,851` still give 851. A list written without spaces after a word can lose a number this way.

So can a number that a no-break, figure or thin space ties to a label ending in one to three digits. `Q3[U+00A0]482` and `Q3[U+00A0]482.5` give nothing, because 3 482 and 3 482.5 could each be one number. `Q3[U+00A0]482,913` gives 482,913, because one number never mixes a space mark and a comma. Text copied from web pages or Word often has such spaces.

Only the letters A to Z count as letters here: `β73.914` is read as 73.914. A number with a digit from another script in it gives nothing. But such a digit counts when the script decides what a comma or space mark joins. In `73,914９` four digits follow the comma, so it groups nothing, and 73 is a number of its own, as in `73,9145`. Only `914９` is dropped.

A list written without spaces, such as 7[U+2009]391,452[U+2009]863, is read as 7, 391,452 and 863.

A plain number and a no-break space before three digits are read as one number: Table 3[U+00A0]482 gives 3,482.

It also can't see numbers in pictures, or numbers a file works out only when it runs.

### Copies it misses even so

| Copy | Source | Target |
|---|---|---|
| fraction copied as a percent | `0.73914` | `73.914 percent` |
| basis points | `0.73914 percent` | `73.914 basis points` |
| truncated | `73.918` | `73.91` |
| rounded twice | `73.9146` | `73.92` |
| one digit | `73.914` | `70` |
| zero | `0.000` | `0` |

It also misses a number that was changed on the way: a sum, a difference, an average, or one converted to other units.

## Forms that can hide or add a number

- A space mark or comma before an underscore group can hide it. In `Table 2[U+00A0]471_731` and `Q3[U+00A0]471_731`, the scan misses 471,731. In a Markdown file it drops both numbers in `f(1,471_731)`.
- The scan drops a dotted number with a decimal comma, such as `7.391.452,85`. In `7.391.452,74.552` or `v2.123.456,74.552`, it loses the next decimal, 74.552, too. A grouped whole number can lose its first group. In `v2.123.456,471,731` the scan reads only 731.
- A grouped decimal can survive a footnote after a full stop. The scan reads `471,731.0.2` as 471,731.0 and `5_482.7.2` as 5,482.7.
- In `2047[U+2003]€` and `€[U+2002]2047`, an em or en space separates the currency sign. The scan treats 2047 as a year and normally only counts the hit.
- A dash or formatting around a hyphen can hide a scale or percent. The scan reads only 73.914 in `73.914‑million` (a nonbreaking hyphen), `73.914–million` (an en dash) and `73.914-**million**`. It also misses the scale with an escaped newline in JSON (`"73.914-\nmillion"`), an HTML space (`73.914-&nbsp;million`), a TeX space (`73.914\,-**million**`) or a Markdown link (`73.914-[million](u)`). In `2047-**percent**` it normally only counts 2047 as a year.

`--expect-unreadable gone` can also excuse a listed path such as `missing/../gone` when the folder and file are missing, or `t.md/../gone` when `t.md` is a regular file.

## Files it can't read

It reads UTF-8 text. A file is listed under `unreadable`, with the reason, when it isn't valid UTF-8, holds a zero byte, starts with `%PDF-` or can't be opened. That catches PDFs, and nearly all spreadsheets, Parquet files and pictures. Nothing in such a file was searched. Inspect it another way.

**Any other file is searched as text, whatever it is.** RTF, PostScript, email attachments and other data stored as plain characters give numbers of their own, so a copy inside one can be missed with no warning. The same goes for the few old encodings that use only plain characters, such as ISO-2022-JP. Convert those files to UTF-8 text first.

## What a hit means

**A hit means that a target number equals a source number, or equals it after one of the changes under "What counts as a match".** The two needn't share a digit: 999.6 matches 1,000 once it's rounded. A hit doesn't mean that anyone copied the number. Short numbers, round numbers and years match by chance all the time. Open the target at that line and column, see what the number is there, and compare it with the source.

- `full precision` with many digits is the strongest sign. `rounded` to two digits is the weakest.
- A hit that was only counted may still be a copy. It's just less likely.
- **No hits doesn't prove that nothing was copied.** It means that no number the script could read matched. Check the files listed under `no_numbers` and `unreadable`, and `numbers_searched` for each source, before you rely on it.

## Tests

```
cd tool && UV_OFFLINE=1 PYTHONDONTWRITEBYTECODE=1 nice -n 10 uv run --no-project --python 3.14 --with pytest python -m pytest -q -p no:cacheprovider test_scan_values.py
```

They take a few seconds. One of them checks that the tables of forms on this page match the forms tested, so change both together.
