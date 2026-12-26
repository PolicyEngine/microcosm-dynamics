

def test_a_runner_without_outcomes_or_person_ids_is_refused_by_name():
    class Nameless(InventedRunner):
        def run_many(self, cases):
            (outcome,) = super().run_many(cases).outcomes
            return BatchResult((replace(outcome, person_ids=None),))

    class Empty(InventedRunner):
        def run_many(self, cases):
            return BatchResult(None)

    for runner, words in (
        (Nameless(), "person_ids differ"),
        (Empty(), "BatchResult"),
    ):
        with pytest.raises(ValueError, match=words):
            run_counted([invented_case()], [{}], runner)
