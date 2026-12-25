# State tables on Social Security coverage of state and local government workers

This page describes two sources of state tables. We retrieved them on 23 December 2026. The page gives no value from any table. The repository holds no copies of the files; "How to fetch the files" explains how to get them.

**Nobody who builds or tests our covered-earnings rules opens these tables until we've fixed, in writing, which ones inform the rules and which ones test them.**

## The two sources

- **Congressional Research Service (CRS) report R46961**, "Social Security Coverage of State and Local Government Employees". Table 1 counts covered and noncovered employees by state.
- **U.S. Census Bureau statistics on public retirement systems**. They come from the Census of Governments and from an annual survey, which Census now calls the Annual Survey of Public Pensions (ASPP). Their state tables count retirement systems, members and beneficiaries.

## Editions and data years

- **CRS:** Congress.gov lists seven versions of the report, on three dates. The table below lists the last version of each date.
  - Version 3, November 10, 2021: data for 2018, which CRS obtained from the Social Security Administration in January 2021.
  - Version 5, March 19, 2024: data for 2021, obtained in February 2024.
  - Version 7, April 8, 2026: data for 2023, obtained in February 2026.
- **Census, printed reports:** the Census of Governments for 1992, 1997 and 2002, each for the fiscal year ending in that year.
- **Census, state tables:** one for each year from 1993 to 2023. The 2004 table gives January 2006 as its revision date, and those for 2007 to 2011 give April 2014.
- The Internet Archive's index lists no such Census table for 2024 or 2025. The 2025 methodology points to data.census.gov, which we didn't search.

## Columns and units

- **CRS, Table 1:** the number of state and local government employees, then the number and percentage with Social Security coverage, and the number and percentage without it. Rows are the states, the District of Columbia, Puerto Rico, "Other" and "Total".
- **Census, 1993 to 2011:** number of systems; total, active and inactive members; and beneficiaries receiving periodic payments.
  - From 1993 to 2006, each state has one row. From 2007, each state also has separate State and Local rows.
- **Census, 2012 to 2023:** the same items as rows of a summary workbook. Each area has columns for State & Local, State, and Local.
- **Census, printed reports:** number of systems and members, by size of system and state.
- **Sampling error:** separate tables for 2004 to 2011 give coefficients of variation, meaning the standard error as a percentage of the estimate. The tables for 2007 to 2011 don't state the unit. The workbooks for 2013 to 2016, 2018 to 2021 and 2023 have a column for them.
- The Census state tables don't state a unit for the counts. The 2004 heading says "(Thousand dollars)", though the columns are counts.

## Who counts as covered

**CRS.** The column headings are the only definition with the table. They read "State and Local Government Employees With Social Security Coverage" and "State and Local Government Employees Without Social Security Coverage". "Other" includes people employed by American Samoa, Guam, the Northern Mariana Islands and the U.S. Virgin Islands.

**Census.** The state tables count members of retirement systems. They have no column or row on Social Security coverage.

- Active members are "current employees of state and local governments", in the 1997 technical documentation. A Census definitions page describes them as employees who pay into a plan, or for whom the sponsoring government pays.
- Inactive members are former employees with a vested right to later benefits, or employees on extended leave who keep their retirement credits.
- Beneficiaries aren't members. They have their own column.

The 1997 report says the Census Bureau asked each system whether its active employees "were also covered under Social Security in connection with their government employment". Systems could answer "all", "some" or "none", and it asked those answering "some" for the number. The code lists name this item Z74, "Number of Members under OASDHI". OASDHI is Social Security's old-age, survivors, disability and hospital insurance.

## What the documents don't state

The CRS table doesn't state:

- which Social Security Administration file or sample the data come from;
- whether it counts any job or only a main job, and whether at one date or over the year;
- how it counts a worker who has both covered and noncovered jobs;
- whether a worker covered only by Medicare counts as noncovered;
- whether it includes students, part-time or temporary workers, election workers, or rehired retirees;
- whether the state is that of the employer or of the worker's home.

The Census documents don't state:

- whether they count a person in two systems twice;
- how they treat students or part-time workers;
- how Census coded item Z74 for a system that answered "all", "some" or "none", or didn't answer;
- which fiscal-year window the 2012 to 2023 workbooks cover.

## Main limits

- CRS combines state and local governments. It has no separate columns for them.
- A note to the 2023 CRS table says "(X)" marks a value "suppressed to prevent data disclosure".
- No Census state table listed here shows members covered by Social Security. Only Census's data files by retirement system hold that item, for some years.
  - The code Z74 appears in the files for 1997 to 2011. It doesn't appear in those for 1993 to 1996 or 2012 to 2016, though the 2012 and 2013 code lists name it.
  - We didn't check the files for 2017 to 2025. Their layouts don't mention Social Security.
- The 1992, 1997 and 2002 reports explain why they print no table of the item. The Census Bureau lacked information for a number of large systems and couldn't develop adequate estimates.
- The Census state and local split describes who runs the retirement system, not who employs the members. A system run by a state can include local government employees.
- Census counts members of retirement systems, not all employees. The 1997 documentation says the counts are for the last month of each system's fiscal year.
- The Census methodology papers for 2002, 2004, 2007 and 2017 describe a full count in years ending in 2 and 7. They describe a sample in the years between. The 2013 paper covers only systems run by states.

## How to fetch the files

The table gives each file's original address, and the capture time of its copy in the Internet Archive. Put the two together in this pattern:

`https://web.archive.org/web/CAPTUREid_/ORIGINAL`

Replace `CAPTURE` with the capture time and `ORIGINAL` with the original address, including any `:80`. For the first Census state table, that gives:

`https://web.archive.org/web/20260825122204id_/https://www2.census.gov/programs-surveys/aspp/tables/1993/aspp-historical-tables/ret93t5.xls`

Compare the size and sha256 of each download with the table. The hashes identify the exact files described here.

There are three exceptions, all CRS files, which came directly from congress.gov:

- Versions 3 and 7: the Internet Archive's index lists no copy, so use the original address.
- Version 5: the archived copy has the same sha256 as the file from congress.gov, so either address works.

## Files

Sizes are in bytes. "Documentation" marks files that hold no table of results.

| Group | Title | Year | Original address | Archive capture | Size | sha256 |
|---|---|---|---|---|---:|---|
| CRS report | Social Security Coverage of State and Local Government Employees, R46961, version 3 | 2018 | <https://www.congress.gov/crs_external_products/R/PDF/R46961/R46961.3.pdf> | none found | 1558468 | `b584867911037f2414d249e9a09c8f128602efa742a504be89e209e8e0ef0d53` |
| CRS report | Social Security Coverage of State and Local Government Employees, R46961, version 5 | 2021 | <https://www.congress.gov/crs_external_products/R/PDF/R46961/R46961.5.pdf> | 20260207080240 | 1153301 | `5d695186d9ca1fb3ac5eecc234c1e2ed032e89db30b51acbc38db531d647aee3` |
| CRS report | Social Security Coverage of State and Local Government Employees, R46961, version 7 | 2023 | <https://www.congress.gov/crs_external_products/R/PDF/R46961/R46961.7.pdf> | none found | 1095282 | `6021b0336ac5d5735d68677d81a6922a6de4b6a457a2b0f73f062ba018f408fb` |
| Census report | 1992 Census of Governments, volume 4, Government Finances, no. 6, Employee-Retirement Systems of State and Local Governments | fiscal year 1991-92 | <http://www.census.gov:80/prod/2/gov/gc/gc92_4_6.pdf> | 19970102024254 | 901919 | `67b35c56ba5738a0828082d0979adbcfdc9f26605dc489662da6d7f3f13eb214` |
| Census report | 1997 Census of Governments, volume 4, Government Finances, no. 6, Employee-Retirement Systems of State and Local Governments | fiscal year 1996-97 | <http://www.census.gov:80/prod/gc97/gc974-6.pdf> | 20011125105302 | 572481 | `f0b42ea219153f0c4374cf3c38f044b55d465ba9b907f989cdf732e73f702bf2` |
| Census report | 2002 Census of Governments, volume 4, Government Finances, no. 6, Employee-Retirement Systems of State and Local Governments | fiscal year 2001-02 | <http://www.census.gov/prod/2004pubs/gc024x6.pdf> | 20050905011939 | 683498 | `82d80220e0d0244f9496cb2d58393e9b30dc2fe26e809aedf55edb2d2917d9c8` |
| Census state table | Table 5. Number and Membership of State and Local Government Employee-Retirement Systems by State | fiscal year 1992-1993 | <https://www2.census.gov/programs-surveys/aspp/tables/1993/aspp-historical-tables/ret93t5.xls> | 20260825122204 | 17920 | `022d0691c9a5b54927bca0d94524173a13943e2c3920c70c8829a5c6c32353fe` |
| Census state table | Table 5. Number and Membership of State and Local Government Employee-Retirement Systems by State | fiscal year 1993-1994 | <https://www2.census.gov/programs-surveys/aspp/tables/1994/aspp-historical-tables/ret94t5.xls> | 20250325063000 | 17920 | `7ddcc5c0d0c3247cb4a7646971e4834229c08f9a0aa6015d19686e9f814b4f18` |
| Census state table | Table 5. Number and Membership of State and Local Government Employee-Retirement Systems by State | fiscal year 1994-1995 | <https://www2.census.gov/programs-surveys/aspp/tables/1995/aspp-historical-tables/ret95t5.xls> | 20260825173038 | 17920 | `b92722846338ed89b1449d3bcad5c7f438d7cc721b25f5df1fbe126644802193` |
| Census state table | Table 5. Number and Membership of State and Local Government Employee-Retirement Systems by State | fiscal year 1995-1996 | <https://www2.census.gov/programs-surveys/aspp/tables/1996/aspp-historical-tables/ret96t5.xls> | 20250316101444 | 17920 | `99fca0809dc43122d19347c0067659c6e7338e2ebca57d77a8f89d68aa622b14` |
| Census state table | Table 5. Number and Membership of State and Local Government Employee-Retirement Systems by State | fiscal year 1996-1997 | <https://www2.census.gov/programs-surveys/aspp/tables/1997/aspp-historical-tables/ret97t5.xls> | 20260825150128 | 17920 | `9904a53efbac7e65ea634c8d26e8c74433905c517b1e724a35567081b12e0f5c` |
| Census state table | Table 5. Number and Membership of State and Local Government Employee-Retirement Systems by State | fiscal year 1997-1998 | <https://www2.census.gov/programs-surveys/aspp/tables/1998/aspp-historical-tables/ret98t5.xls> | 20260111054226 | 17920 | `3bd738331891318178bde8804ce9ec1e93a655d7743cf4466f1affe9fb3a5e31` |
| Census state table | Table 5. Number and Membership of State and Local Government Employee-Retirement Systems by State | fiscal year 1998-1999 | <https://www2.census.gov/programs-surveys/aspp/tables/1999/aspp-historical-tables/ret99t5.xls> | 20250304144033 | 17920 | `98aa6c53958aff8880b2e8200711bddd395a2dc456654bda87db406ae7314c3b` |
| Census state table | Table 5. Number and Membership of State and Local Government Employee-Retirement Systems by State | fiscal year 1999-2000 | <https://www2.census.gov/programs-surveys/aspp/tables/2000/aspp-historical-tables/ret00t5.xls> | 20250301143831 | 17920 | `d8b90123ba243b1691f06eb213ce23f49a03144e1e9690a2f91805efa3712dff` |
| Census state table | Table 5. Number and Membership of State and Local Government Employee-Retirement Systems by State | fiscal year 2000-2001 | <https://www2.census.gov/programs-surveys/aspp/tables/2001/aspp-historical-tables/ret01t5.xls> | 20250408143720 | 17920 | `6a5c0d35afdb0efc9dc459d83bb7c2c8774fe47fd150c200224e828f5ca83c8e` |
| Census state table | Table 5. Number and Membership of State and Local Government Employee-Retirement Systems by State | fiscal year 2001-2002 | <https://www2.census.gov/programs-surveys/aspp/tables/2002/aspp-historical-tables/ret02t5.xls> | 20240508170001 | 19456 | `066fee66b918284e4f99ebe14f30f272ab371241ca7bf7354892c562f30621fa` |
| Census state table | Table 5. Number and Membership of State and Local Government Employee-Retirement Systems by State | fiscal year 2002-2003 | <https://www2.census.gov/programs-surveys/aspp/tables/2003/aspp-historical-tables/2003ret05.xls> | 20260825200512 | 19456 | `4f500f2a0bf43e0d56fd30db4cef69278a1a0bef972a0f30e6353e213aa79ea4` |
| Census state table | Table 5a. Number and Membership of State and Local Government Employee-Retirement Systems by State | fiscal year 2003-2004 | <https://www2.census.gov/programs-surveys/aspp/tables/2004/aspp-historical-tables/2004ret05a-xls.xls> | 20260825195613 | 20480 | `59a54d1c98dfa68e85dc5cd99240d33bd1db25fe671d809ae7251f8bd942de32` |
| Census state table | Table 5a. Number and Membership of State and Local Government Employee-Retirement Systems by State | fiscal year 2004-2005 | <https://www2.census.gov/programs-surveys/aspp/tables/2005/aspp-historical-tables/2005ret05a-xls.xls> | 20250222174022 | 23040 | `a642bbff36674f036ef102cd47294c22bf2a7d08da9f17cbef4ca7c2e15d9171` |
| Census state table | Table 5a. Number and Membership of State and Local Government Employee-Retirement Systems by State | fiscal year 2005-2006 | <https://www2.census.gov/programs-surveys/aspp/tables/2006/aspp-historical-tables/2006ret05a-xls.xls> | 20241207161458 | 19968 | `dcf9288185bb94cc6e4e1ea84ffa5504e2928c6bc395a02f8c30b3d91acc8deb` |
| Census state table | Table 5. Number and Membership of State and Local Public-Employee Retirement Systems by State | fiscal year 2007 | <https://www2.census.gov/programs-surveys/aspp/tables/2007/aspp-historical-tables/2007ret05.xls> | 20260825071919 | 37888 | `768e59fa42ef02f11b083d464d88695f18fffe3cc91756b89042342ef6b1c8e1` |
| Census state table | Table 5a. Number and Membership of State and Local Public-Employee Retirement Systems by State | fiscal year 2008 | <https://www2.census.gov/programs-surveys/aspp/tables/2008/aspp-historical-tables/2008ret05.xls> | 20260825191818 | 39424 | `c33a481a5b6a3826db0bd9bf2e4474683e2c74e5b31dc43c5bca4b9746c2ae35` |
| Census state table | Table 5a. Number and Membership of State and Local Public-Employee Retirement Systems by State | fiscal year 2009 | <https://www2.census.gov/programs-surveys/aspp/tables/2009/aspp-historical-tables/2009ret05.xls> | 20250323144555 | 38400 | `e900c20d66c366c8d074034bc63af5c8ba11af6c77a3d103b5d1cae75aa6be0b` |
| Census state table | Table 5a. Number and Membership of State and Local Public-Employee Retirement Systems by State | fiscal year 2010 | <https://www2.census.gov/programs-surveys/aspp/tables/2010/aspp-historical-tables/2010ret05.xls> | 20230524034109 | 37888 | `230c2e50f6de50c7003c017422b0d8a48068a3006f450eada41bbb39c1782014` |
| Census state table | Table 5a. Number and Membership of State and Local Public-Employee Retirement Systems by State | fiscal year 2011 | <https://www2.census.gov/programs-surveys/aspp/tables/2011/aspp-historical-tables/2011ret05.xls> | 20210513054009 | 46592 | `a5b60e3d66396ad486ea739083de825fff010eaec6157d4f506180f228e9f628` |
| Census state table | 2012 ASPP summary workbook, sheet "Table 1 - Detailed and or summa" | 2012 | <https://www2.census.gov/programs-surveys/aspp/tables/2012/aspp-historical-tables/2012asppsummary.xlsx> | 20241209060107 | 50653 | `750e966ee6b441f642abb722a8530d3b95be1cac9b3426ff23b12f507d826d73` |
| Census state table | 2013 ASPP summary workbook, sheet "Table 1 - Detailed and or summa" | 2013 | <https://www2.census.gov/programs-surveys/aspp/tables/2013/aspp-historical-tables/2013asppsummary.xlsx> | 20210409142536 | 80510 | `5c380279f80468692a359df002cf685e7062294c0756349f414377d3fa2994dd` |
| Census state table | 2014 ASPP summary workbook, sheet "Table 1 - Detailed and or summa" | 2014 | <https://www2.census.gov/programs-surveys/aspp/tables/2014/aspp-historical-tables/2014asppsummary.xlsx> | 20210413133828 | 80637 | `5e8e52e12d7b5462b6eeacdf5e995b85cbf999c4cd8c6cbaadc83efd4f77da89` |
| Census state table | 2015 ASPP summary workbook, sheet "Table 1 - Detailed and or summa" | 2015 | <https://www2.census.gov/programs-surveys/aspp/tables/2015/aspp-historical-tables/2015asppsummary.xlsx> | 20201101190159 | 88301 | `5ae7b33a4e55696eacb340f1be5e6f561db4dffe42d87479e6ab63bd5a22434e` |
| Census state table | 2016 ASPP summary workbook, sheet "Table 1 - Detailed and or summa" | 2016 | <https://www2.census.gov/programs-surveys/aspp/tables/2016/aspp-historical-tables/2016asppsummary.xlsx> | 20210418085547 | 88055 | `3fbd45a949c974d1408bd52cbefcbf80152ba3ffdc124cbad02bb2185df5d3f9` |
| Census state table | 2017 ASPP summary workbook, sheet "Table 1 - Detailed and or summa" | 2017 | <https://www2.census.gov/programs-surveys/aspp/tables/2017/aspp-historical-tables/2017asppsummary.xlsx> | 20200513174054 | 51862 | `a2159f24b22264ada73f81bcec10ccab5c0f039885dd973f6e8d0f114f41b14c` |
| Census state table | 2018 ASPP summary workbook, sheet "Table 1 - Detailed and or summa" | 2018 | <https://www2.census.gov/programs-surveys/aspp/tables/2018/aspp-historical-tables/2018asppsummary.xlsx> | 20200518135407 | 88799 | `17ea395aa8b7043bbc62cecf69dcb602eaf05b88c54d5501719b888edabdd01e` |
| Census state table | 2019 ASPP summary workbook, sheet "Table 1 - Detailed and or summa" | 2019 | <https://www2.census.gov/programs-surveys/aspp/tables/2019/aspp-historical-tables/2019asppsummary.xlsx> | 20201031062117 | 56731 | `fc7e10cea3c096b1106aa76421cd32739c33ba6dd4e471e1c9c670a82f940ad2` |
| Census state table | 2020 ASPP summary workbook, sheet "Table 1 - Detailed and or summa" | 2020 | <https://www2.census.gov/programs-surveys/aspp/tables/2020/2020asppsummary.xlsx> | 20240520201015 | 60171 | `f02a955e1cd2d026f993d0a2258f93e3bd2616e028954a39a9706ed6afb9c720` |
| Census state table | 2021 ASPP summary workbook, sheet "Table 1 - Detailed and or summa" | 2021 | <https://www2.census.gov/programs-surveys/aspp/tables/2021/2021asppsummary.xlsx> | 20220619042501 | 56422 | `24845378a0c1bc9490c466c754173a59d5d3cb9170db56f848e561b0280b31c1` |
| Census state table | 2022 ASPP summary workbook, sheet "Table 1 - Detailed and or summa" | 2022 | <https://www2.census.gov/programs-surveys/aspp/tables/2022/aspp-historical-tables/2022ASPPsummary.xlsx> | 20240423142343 | 35032 | `b51aa7f9ddbd279cdbd74476189fb33e8add351b04b318d55a771ed18d4186ff` |
| Census state table | 2023 ASPP summary workbook, sheet "Table 1 - Detailed and or summa" | 2023 | <https://www2.census.gov/programs-surveys/aspp/tables/2023/aspp-historical-tables/2023ASPPsummary.xlsx> | 20241101224308 | 58790 | `8519fda727a605b52e575a1bbf0468788631c8006b79a5d0f3bfa495019b91e3` |
| Census sampling error | Table 5b. Coefficient of Variation for Number and Membership, companion to Table 5a | fiscal year 2003-2004 | <https://www2.census.gov/programs-surveys/aspp/tables/2004/aspp-historical-tables/2004ret05b-xls.xls> | 20260825195613 | 21504 | `758ba5db2c42b2239a4e9c8e4d2a003dac9df04d1c9695b6cbc32b1aaf7d370d` |
| Census sampling error | Table 5b. Coefficient of Variation for Number and Membership, companion to Table 5a | fiscal year 2004-2005 | <https://www2.census.gov/programs-surveys/aspp/tables/2005/aspp-historical-tables/2005ret05b-xls.xls> | 20250222174024 | 20992 | `b941a8292912088667ed03077b343447d01f76867c894e1cb4bc476998d45150` |
| Census sampling error | Table 5b. Coefficient of Variation for Number and Membership, companion to Table 5a | fiscal year 2005-2006 | <https://www2.census.gov/programs-surveys/aspp/tables/2006/aspp-historical-tables/2006ret05b-xls.xls> | 20241208201329 | 20992 | `779c40cfc59b077f04fd1fd650eb3df02da7e69c0b21e9e3b6146d6831680928` |
| Census sampling error | Table 5b. Coefficient of Variation (CV) Values, companion to Table 5 | fiscal year 2007 | <https://www2.census.gov/govs/retire/2007ret05b.xls> | 20170722030602 | 38400 | `c98319a5ff486a376dc1c4f31b4cc903d9863a3251abefa31af47a4ad6d89a4c` |
| Census sampling error | Table 5b. Coefficient of Variation (CV) Values, companion to Table 5a | fiscal year 2008 | <https://www2.census.gov/programs-surveys/aspp/tables/2008/aspp-historical-tables/2008ret05b.xls> | 20260825191820 | 48640 | `cb849e23e3bd6d5f1a45699214f6fa04661fc502c6ee0b6aa8a8c246c2cf125d` |
| Census sampling error | Table 5b. Coefficient of Variation (CV) Values, companion to Table 5a | fiscal year 2009 | <https://www2.census.gov/programs-surveys/aspp/tables/2009/aspp-historical-tables/2009ret05b.xls> | 20250324195832 | 40448 | `e4f902d0d59dc19d4e2b7f5346c1e55a7adebb0e97e80e8be3f8bfdfa2951fa4` |
| Census sampling error | Table 5b. Coefficient of Variation (CV) Values, companion to Table 5a | fiscal year 2010 | <https://www2.census.gov/programs-surveys/aspp/tables/2010/aspp-historical-tables/2010ret05b.xls> | 20230524043722 | 40448 | `583949622af6f18f24ddfd4ea0543c62cb478e390fd085eb10b18be272bd24c4` |
| Census sampling error | Table 5b. Coefficient of Variation (CV) Values, companion to Table 5a | fiscal year 2011 | <https://www2.census.gov/programs-surveys/aspp/tables/2011/aspp-historical-tables/2011ret05b.xls> | 20210513120442 | 39936 | `25fa143e018966bd921e45042dd3d3c1b2c9d313d7791c4e6a4258490c1cf02c` |
| Documentation | Technical Documentation, 1997 Census of Governments, Employee Retirement Systems phase | 1997 (fiscal years ended July 1996 to June 1997) | <http://www.census.gov:80/govs/retire/97retdoc.txt> | 20030114112436 | 30371 | `b6df4b6e7674840d8eba62ecc1b19b948f2ea5aaf6fca91aa48faeb38376b1ff` |
| Documentation | Technical Documentation, 1998 Annual Survey of State and Local Government Employee-Retirement Systems | 1998 (fiscal years ended July 1997 to June 1998) | <http://www.census.gov:80/govs/retire/98retdoc.txt> | 20000815195210 | 33199 | `fd194e18ca41bef960c272f1981ca097e5229235adbc910cc9986509871193b6` |
| Documentation | Item code list for the 1997 retirement unit file | 1997 | <http://www.census.gov:80/govs/retire/retcod97.txt> | 20030114130117 | 3366 | `448afae03186e9798a590607e2b2bfb5669c0142a6b76d5179790db7893ea7a2` |
| Documentation | Item code list for the 1998 retirement unit file | 1998 | <http://www.census.gov:80/govs/retire/retcod98.txt> | 20000815195430 | 2958 | `4879f6eab0aa5d708b161a583b9e765c0e46507f3c5e47360dc9fae0aff3b183` |
| Documentation | State & Local Public Retirement Systems: Definitions | not stated | <http://www.census.gov/govs/retire/definitions.html> | 20100327054025 | 38612 | `abbfd1a656ae640019d369fade987608547432267b5d06b659d09b79b1d1d99e` |
| Documentation | 2012 Pension Estimates Documentation | 2012 | <https://www2.census.gov/govs/retire/2012_supporting_documentation.xls> | 20170723004512 | 41984 | `ad9ac64f07bae4283d608cf2c9a8a2b1184253df35d4112eea7439cf32d9f579` |
| Documentation | 2013 Pension Estimates Documentation | 2013 | <http://www2.census.gov/govs/retire/2013_support.xls> | 20140926155748 | 41984 | `1cb04dc9a314dda2688b015b09cdb1d3c244530c6637fc6c87adde7929be2268` |
| Documentation | 2002 Census of Public Employee Retirement Systems Methodology | 2002 | <https://www2.census.gov/programs-surveys/aspp/technical-documentation/methodology/2002/2002surveymeth.pdf> | 20240508170006 | 18073 | `0c97f9f56d3e9123d5385bc996ec5d327c39c635a667a4eaf2cbb34164815626` |
| Documentation | 2004 Annual Survey of Public Employee Retirement Systems Methodology | 2004 | <https://www2.census.gov/programs-surveys/aspp/technical-documentation/methodology/2004/2004surveymeth.pdf> | 20240808040230 | 27560 | `07d48fb5a0cec159f2a93d1d18b7f5d3959c88200fbd37192af180561470551e` |
| Documentation | 2007 Census of State and Local Public Employee Retirement Systems Methodology | 2007 | <https://www2.census.gov/programs-surveys/aspp/technical-documentation/methodology/2007/2007surveymeth.pdf> | 20210505150354 | 18118 | `34f28b78265f1f89e3990fcf877c1bd39c9826e1c3664f528c55e13b0a619223` |
| Documentation | Survey Methodology for the 2013 Annual Survey of Public Pensions: State-Administered Defined Benefit Data | 2013 | <https://www2.census.gov/programs-surveys/aspp/technical-documentation/methodology/2013/2013surveymeth.pdf> | 20210411181843 | 28945 | `f6ee7063b699060ec738abd9cc578a733bdeccdbda0abd26d6e9216e76331311` |
| Documentation | 2017 Census of Governments: Finance, Survey of Public Pensions: State- and Locally-Administered Defined Benefit Data Systems Methodology | 2017 | <https://www2.census.gov/programs-surveys/aspp/technical-documentation/methodology/2017/2017surveymethodology.pdf> | 20201007212309 | 103799 | `db3bd7078a32705253beb214e91c7f650bfa8802affcabfa31e94b1856a19f23` |
| Documentation | File layout, individual unit file, 2012 to 2016 | 2012 to 2016 | <https://www2.census.gov/govs/retire/2012_2016_file_layout.pdf> | 20210319202427 | 86969 | `cef089501df47e7d2b1acea6afcd8abca95a3672dec23832359476f3fa4653dd` |
