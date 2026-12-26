"""One hash of tables with copies, without the sentence that explains them."""
import hashlib, json
from tests.group_breakdowns import test_respondents as t

out = []
for seed in range(6):
    for table in t._all_tables(t.with_copies(t.people(t.SIXTY_EACH, seed))):
        table.get("conventions", {}).pop("respondents", None)
        out.append(table)
print("copies without the sentence", hashlib.sha256(json.dumps(out).encode()).hexdigest())
