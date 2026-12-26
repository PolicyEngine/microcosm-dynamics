"""Hashes of tables without source ids, to compare two versions."""
import hashlib, json, sys
from tests.group_breakdowns import test_respondents as t

def sha(x):
    return hashlib.sha256(x.encode()).hexdigest()

rounded = json.dumps([t._rounded(e) for e in t._uneven_tables()])
print("uneven rounded", sha(rounded))
whole = json.dumps([[e for e in t._uneven_tables(s)] for s in range(12)])
print("uneven bytes  ", sha(whole), len(whole))
plain = json.dumps([[e for e in t._all_tables(t.people(t.SIXTY_EACH, s))] for s in range(12)])
print("plain bytes   ", sha(plain), len(plain))
copied = json.dumps([t._rounded(e) for e in t._all_tables(t.with_copies(t.people(t.SIXTY_EACH, 7)))])
print("copied rounded", sha(copied))
