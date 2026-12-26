import tests.open_population.test_stream_injection as t

sources = t.repository_sources()
hits = set(t.scan_sources(sources))
known = (
    t.KNOWN_SEALED_TYPE_CHECKS
    | t.KNOWN_CALLS_INTO_THE_PACKAGE
    | t.KNOWN_USES_BY_THE_ALIGNED_RUN
    | t.KNOWN_USES_BY_THE_YEAR_STORE
)
print("found, not listed:", *sorted(hits - known), sep="\n  ")
print("listed, not found:", *sorted(known - hits), sep="\n  ")
found, pinned = t.stream_reader_census(sources), set(t.STREAM_READERS)
print("readers found, not listed:", *sorted(found - pinned), sep="\n  ")
print("readers listed, not found:", *sorted(pinned - found), sep="\n  ")
print("has fertility.py:", any(s.path.endswith("baselines/fertility.py") for s in sources))
