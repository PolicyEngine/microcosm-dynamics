"""Print what the scan of stream readers finds beyond its two lists."""

from tests.open_population import test_stream_injection as scan

sources = scan.repository_sources()
hits = set(scan.scan_sources(sources)) - scan.KNOWN_SEALED_TYPE_CHECKS
print(len(hits), "uses beyond the list")
for hit in sorted(hits):
    print(" ", hit)
print(scan.stream_reader_census(sources) ^ set(scan.STREAM_READERS))
