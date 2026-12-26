# Track B G: the gross-benefit layer

**Verification class: statutory conformance. Admitted scope: gross monthly
benefits for supported invented or published statutory cases only; no
population, behavioral or forecast claim.**

**Status: build-only, 2026-09-29; statutory delayed-credit convention
(#494), 2026-10-11; review fixes through 2026-10-25. No real-data
computation.** Inputs are invented families and SSA's published worked
examples.

The Track B design lives outside this repository, at
`microcosm-launch-evidence/dynasim-parity-20260909/trackb-design-20260928.md`
(revision 3, SHA-256 prefix `6fd6f4aa5a83da80`). Its §3.1 row G asks for "family
maximum, age and dual-entitlement reductions, monthly family payment;
unsupported family configurations flagged", verified by "statutory worked
examples, Python reference cases, and an Axiom differential where a pinned
rule exists". §3.2 gives G the verification class **statutory conformance**
and admits "gross benefits for supported family configurations only". Max's
ruling d515 (2026-09-28) adopted §10 question 9's default: a Python reference
now, with Axiom differentials as diagnostics once a pinned rule exists.

- Code: `src/populace_dynamics/track_b/gross_benefits.py`.
- Tests:
  - `tests/test_track_b_gross_benefits.py` covers the worked examples,
    boundaries, households, the 403(a)(5) guard and refusals.
  - `tests/test_track_b_gross_benefits_properties.py` holds the Hypothesis
    invariants and the differentials against `ss/benefits.py`,
    `ss/statutory_delayed_credit.py` and the sealed ledger's rounding.
  - `tests/test_track_b_gross_benefits_oracle.py` checks the policyengine-us
    bundle (skipped without a checkout).
- Sources: `tests/data/track_b/gross_benefit_sources/`. The manifest pins each
  URL, UTC retrieval time, byte count and SHA-256.

## Input boundary and threat model

Every public argument and declaration field declares a schema. Scalar
values must have the exact built-in declared type (`type(x) is T`); `bool`
is not an integer. Number encodings retain their documented conversion to
owned built-in `Fraction` values. Enum values must be canonical members of
the declared enum, compared by identity. Declarations must have the exact
declared Track B class and are rebuilt field by field through that schema.
Every nonmapping collection slot declares either ordered-sequence or
unordered-membership semantics. An ordered slot accepts exact built-in
`tuple` and `list` values and snapshots every element, in order, into a
tuple. It rejects `set` and `frozenset`: order and multiplicity cannot be
recovered from an unordered container. A membership slot accepts exact
built-in `tuple`, `list`, `set` and `frozenset` values and normalizes to a
frozenset after checking every raw element. Dictionaries
must yield exactly their length in distinct valid keys. Subclasses,
`__class__` impersonation, custom mappings and iterators are input errors.
For compatibility with R1's immutable parameter declarations, its read-only
mapping views are unwrapped only when their backing object is an exact
built-in dictionary; that dictionary then follows the same schema.

Every raw dictionary key and value is checked before constructing the
snapshot. Monetary histories and keyed record or share mappings retain
their key-value associations; they are not membership sets. Normalization
must not collapse distinct raw keys. The declared `compute` slot uses
`callable()` and preserves the callback object, including callable
dataclasses. Callback results still require the proper layer's computation
seal. Each public call validates and detaches
its inputs once; private helpers compute on that owned snapshot. Derived
statutory rates belong to that snapshot only. No caller-object identity
cache carries validation across calls, so mutation between calls is checked
again. Invalid inputs create no denominator row.

An evaluator checks provenance: a value was computed by its own Track B
layer, has an unaltered declared payload, and has the right layer and type.
It does not check freshness or attribution. A callback may return a genuine result computed
earlier or re-raise a genuine refusal computed earlier. The supported
result counts as supported; the refusal counts with its own reason. Which
family the caller assigns that value to is the caller's declaration, just
like the key and weight. The evaluator cannot independently verify those
declarations. Track B guarantees that only values it computed enter a
denominator and that every value entering its functions passes its schema.

This is a public API contract. It makes no claim about code that reaches
private implementation names, monkeypatches modules, or mutates an input from another
thread during a call. Statutory amounts, coverage refusals, source captures
and worked-example figures are unchanged. The strict container contract
supersedes the earlier acceptance of one-shot iterators and the acceptance
of sets in ordered slots. These are representation narrowings, not new
statutory readings. Equivalent built-in list controls retain their amount
and refusal assertions.

Executed boundary invariants are: exact type and enum-member admission;
validation of all raw container members before hashing; invalid-before-
refusal precedence with zero denominator rows; callback preservation and
sealed-result checking; one parameter snapshot per public family call;
and revalidation after mutation between calls. The schema-wide Hypothesis
checks and reviewer counterexamples are in
`tests/test_track_b_input_schema.py`. Existing statutory, rounding,
monotonicity, order-independence and denominator invariants below remain in
force. No new statutory interpretation is introduced by this boundary.

The shared external `SSAParameters` declaration retains its exact built-in
integer, float and text encodings, as the prior boundary did. Its numeric
leaves must still be finite and its field shapes must match the schema;
consumed monetary values use exact `Fraction` arithmetic. Decimal and
Fraction objects are detached. This representation compatibility does not
admit subclasses or custom scalar behavior.

Call-layout caches hold signature metadata only: positional counts, keyword
names and declared defaults. They never retain supplied values. A schema-wide
Hypothesis differential compares positional, keyword, mixed and omitted-default
calls with Python's signature binding, including missing, duplicate and unknown
arguments. Reusing a layout with fresh values must use the new values. These
checks are in
`test_every_public_argument_and_declaration_field_declares_a_schema`.

Private derived declarations and field replacements invoke their original
initializers, retaining domain checks without re-entering the public schema.
The G snapshot property and
`test_r2_r3_snapshot_each_parameter_bundle_once_per_public_call` assert zero
public declaration-constructor calls inside family, RET, ARF, recomputation
and grace computations after their input fixtures have been built. A
deliberate return to a public constructor fails these checks.

`test_all_valid_public_argument_controls_still_compute` checks each public
function and guard method against valid controls while counting schema
entries. Each call enters its public argument schema exactly once; internal
guard evaluation and date formatting use private helpers. The same property
checks invalid-date and out-of-order errors and an unknown-history refusal:
errors leave no denominator row, while a legal refusal retains one row.
Callbacks in this check return precomputed sealed results so separate public
calls made by user callback code do not count as internal revalidation.

Every public reader of a registered declaration, sealed value or stateful
guard, including a property getter called through `fget` and reachable
methods and dunders, checks the exact registered receiver
type and its argument schemas before attribute access or protocol use.
Seal validation begins with this exact-type check. A foreign receiver or
argument whose hooks raise a genuine refusal remains `InvalidFamilyInput`,
with zero hook calls and zero denominator rows. Genuine sealed results
retain their existing seal checks. The five savings-clause guard getters
retain their valid values and one receiver-schema entry per getter.

The reader boundary also covers exact registered objects whose public
fields were altered after construction. Generated representation, equality,
ordering and hash readers validate the receiver's current declaration or
seal before using those fields. Refusal seals include exception `args`,
which Python's string and representation methods consume. Direct public
`__post_init__` calls revalidate their fields; an internal initialization
marker only avoids repeating the same work during a checked constructor
and is removed when that constructor returns or raises. This marker is
not a freshness or attribution check.

Integrity covers the declared computation and refusal payload, including
exception `args` consumed by string and representation readers. Undeclared
instance attributes on sealed values are input errors, including those
that shadow registered methods; otherwise an unchanged monetary payload could invoke a
caller-supplied `items` or `__reduce__` hook. Permitted exception notes must
be an exact list of exact strings. Notes, traceback and context bookkeeping
do not determine statutory money or the counted refusal reason and do not
establish freshness or family attribution.
Raw keyword names must be exact strings before named-argument binding or
keyword lookup, including unbound readers and direct constructors.

These reader guards cover the registered G/R2/R3 declarations, computed
results, refusals, outcomes, denominator and stateful savings guard.
Imported standard-library APIs and external R1/SSA classes are not newly
wrapped. Their data pass the appropriate declared schemas when entering
the statutory layer. Public method identity belongs to this callable
boundary even when the method is not a declared monetary field.
Canonical enum tokens are checked by identity at statutory boundaries.
Inherited standard-library `Enum` factories and introspection remain
caller-side composition, like imported `Fraction` or `dataclass`
machinery; they are not alternative statutory evaluators. This reader
contract does not cover every attribute imported into a module.
This does not admit foreign enum classes as statutory reader arguments:
those must reject before enum-member iteration or other class hooks.

Public class metadata methods validate the class receiver and arguments
before lineage or typing operations. Foreign metaclasses are rejected
before descriptor hooks, including a custom `__mro__` descriptor.
Ordinary subclass definitions and generic aliases remain usable; the
existing exact-type admission rule still rejects subclass instances.

Direct declaration reinitialization rejects instance method shadows before
its generated initializer can dispatch `__post_init__`; inert extra
declaration metadata remains usable. Public dunder writers, including
`__notes__` and `__dict__`, validate values before assignment. Extra
post-init arguments are checked before field reads, and recursive
reader mappings produce `InvalidFamilyInput` without a denominator row.
Stored instance-dictionary keys also require exact built-in strings
before attribute lookup. A string subclass stored under a field or
method name can otherwise execute its equality hook inside Python’s
dictionary lookup, even when the receiver and requested name have
the correct types. This rule covers declaration snapshots and public
attribute readers on declarations, sealed values and the stateful guard.

| Additional boundary invariant | Executing test |
| --- | --- |
| Every reader argument rejects foreign values before hooks | `test_public_reader_arguments_reject_foreign_values_before_hooks`; Hypothesis `test_public_reader_argument_schema_property` |
| A nested evaluator rejects a foreign callback result before its `__class__` hook can raise a genuine refusal | `test_nested_evaluator_rejects_foreign_callback_result_without_class_hook` |
| Generated sealed and declaration readers check altered public fields before hooks | `test_sealed_reader_checks_mutated_fields_before_hooks`; `test_declaration_reader_checks_mutated_fields_before_hooks` |
| Refusal string/representation readers bind exception arguments to their seal | `test_refusal_reader_seal_covers_exception_arguments` |
| Direct public post-init calls revalidate declarations and sealed results before field hooks | `test_direct_post_init_revalidates_declaration_before_collection_hooks`; `test_direct_post_init_revalidates_sealed_result_before_field_hooks` |
| Direct construction rejects foreign constructor arguments before hooks | `test_public_new_rejects_foreign_constructor_argument` |
| Reader and constructor keyword names reject string subclasses before binding, comparison or formatting hooks | `test_public_reader_keyword_names_reject_before_binding_hooks`; `test_public_constructor_keyword_names_reject_before_binding_hooks` |
| Shadowed instance methods cannot execute through sealed serialization or mapping readers | `test_sealed_serialization_readers_reject_instance_method_shadowing`; `test_sealed_mapping_comparison_rejects_instance_method_shadowing` |
| Generated keyword names and unexpected sealed instance attributes reject before hooks | Hypothesis `test_keyword_names_and_instance_shape_reject_before_hooks` |
| Public class metadata readers check foreign receivers, arguments and keyword names while retaining valid alias/subclass behavior | `test_public_class_readers_reject_foreign_receivers_arguments_and_keywords`; `test_valid_class_metadata_hooks_keep_generic_alias_and_subclass_behavior` |
| Foreign metaclasses with raising or lying descriptors reject before class-lineage hooks | Hypothesis `test_class_metadata_rejects_foreign_metaclass_before_descriptor_hooks` |
| Every ordinary public argument and declaration field rejects foreign values before hooks | `test_every_public_argument_rejects_genuine_refusal_hooks`; `test_every_declaration_field_rejects_genuine_refusal_hooks` |
| Extra direct post-init arguments reject before field reads | Hypothesis `test_public_post_init_rejects_extra_foreign_arguments_before_field_reads` |
| Public dunder writers check foreign values before hooks | Hypothesis `test_public_dunder_writers_reject_foreign_values_before_hooks` |
| Recursive reader mappings reject as input errors with zero denominator rows | Hypothesis `test_public_reader_rejects_cyclic_mapping_as_invalid_input` |
| Direct declaration initialization rejects method shadows while retaining inert extra metadata | Hypothesis `test_public_declaration_init_rejects_instance_method_shadowing`; `test_direct_declaration_init_preserves_inert_extra_metadata` |
| Stored instance-dictionary keys reject before snapshot, reader or initializer lookup hooks, including external and nested declarations | Hypothesis `test_public_attribute_dictionary_keys_reject_before_lookup_hooks` |
| Foreign enum classes reject before metaclass iteration; registered canonical members remain usable | Hypothesis `test_foreign_enum_rejects_before_metaclass_iteration`; `test_reader_enum_schema_rejects_foreign_enums_and_keeps_canonical_members` |
| Exact integer dime-validation checks preserve the prior Fraction comparison and multiplication decisions | Hypothesis `test_dime_validation_matches_legacy_fraction_arithmetic` |
| Constructor introspection preserves the full declared initializer signature, defaults and displayed form while runtime keyword validation remains guarded | Hypothesis `test_every_public_argument_and_declaration_field_declares_a_schema` |
| Newly guarded inherited exception and mapping readers have exact public-member and argument inventories and retain valid behavior | `test_public_api_has_no_unclassified_name_field_or_argument`; `test_cross_layer_public_names_and_members_have_explicit_audit_coverage`; Hypothesis `test_all_valid_public_argument_controls_still_compute` |
| Exception note writes validate an exact list of exact strings before preserving its identity, so Python add_note appends to the stored list; later reads revalidate notes | Hypothesis `test_all_valid_public_argument_controls_still_compute`; Hypothesis `test_public_dunder_writers_reject_foreign_values_before_hooks` |
| Public calls retain their once-only argument-schema boundary; trusted private helper aliases unwrap every public guard layer | Hypothesis `test_all_valid_public_argument_controls_still_compute`, retaining its unchanged `assert not repeated` |

Performance optimizations retain the same schemas and seal checks.
Cached identities, reader flags and field names describe registered
classes; no caller value or validation result is cached. Dime validation
uses equivalent exact integer checks, pinned against the prior Fraction
comparison and multiplication by the property above, including large
signed numerators and positive denominators.
The `OwnBenefit`, `Beneficiary` and `WorkerRecord` post-init bodies
read their already-validated fields directly after their existing
field-validation step. Public constructor and post-init wrappers,
stored-key checks, field schemas, domain checks and normalization
order remain in force. The altered-field, direct-post-init, stored-key
and constructor-shadow regressions execute those boundaries; existing
family-total, proportional-share and beneficiary-order properties
cover the unchanged computation.

These tests use invented values and genuine earlier refusals only. They
assert `InvalidFamilyInput`, zero foreign hook calls and zero denominator
rows. Each adversarial callback attempts the reader and then returns a
genuine computed result if that reader silently succeeds. A scalar reader
return therefore cannot make the evaluator hide a permissive reader. The
completion report records the executed and reverted deliberate mutations, including the exact changes and failing test names.

### Collection inventory and round-15 invariants

| Slots | Kind and reason |
| --- | --- |
| `WorkerRecord.cola_percents`; `increase_by_colas.percents` | Ordered events. Act 215(i)(2)(A)(ii) floors after each increase, so both order and repeated equal increases affect money. |
| `HouseholdRecord.beneficiaries`; `family_benefits.beneficiaries` | Ordered rows. Preserve every declaration so duplicate identities still produce their input error rather than disappearing. |
| `count_family_outcomes.outcomes`; `weighted_record_total.outcomes`; `weighted_mean_record_total.outcomes` | Ordered observations. Preserve every row so duplicate outcome keys remain input errors; distinct keys retain every count and weight. |
| `RecordState.deferred_refusal` | Ordered fixed pair of reason and detail; the two positions have different types and meanings. |
| `Beneficiary.conditions`; `WorkerRecord.conditions`; `RecordState.conditions` | Membership of canonical condition enums. Repeating the same condition changes neither money nor refusal precedence. |
| `SSAParameters.pia_factors`, `early_monthly_rates`, `spousal_early_monthly_rates`, `fra_months_by_birth_year`, `delayed_credit_by_birth_year`, including each schedule pair | Ordered bracket arrays and schedules. Positions and increasing year order determine the applicable rates; no entry may silently disappear. |
| `FamilyBenefits.beneficiaries` (computed output) | Ordered beneficiary results, preserving every row. |
| `december_cola_percent`, parameter `nawi` and `wage_base`, redistribution mappings, household `records` and `guards`, and computed record/reason mappings | Keyed associations in exact dictionaries or checked computed mapping views. Each raw key and value is validated; normalization collisions are rejected. The count/weight value in a reason mapping is an ordered fixed pair. |

No membership field carries an amount, an event count or a weight.
Canonical flags have no alternate numeric encodings. The R2/R3 inventories
below additionally admit exact calendar months; equivalent representations
identify the same month and cannot create a second statutory credit.

The invented reviewer witness `increase_by_colas(1, [10, "10"])` remains
$1.20: the first increase gives $1.10 and the second is dime-floored from
$1.21. Starting from $100 gives $121. Both set forms are now input errors,
including mixed integer, text, Fraction, Decimal and float encodings. This
is the same per-event rounding already required by Act 215(i)(2)(A)(ii),
not an additional published worked example.

`tests/test_track_b_gross_benefits_fix_round_15_collections.py` executes:

- `test_ordered_colas_equal_the_element_by_element_dime_fold`: Hypothesis
  compares each ordered COLA input with an independent per-element fold.
- `test_denominator_sequences_preserve_duplicate_key_errors`: Hypothesis retains
  duplicate-key input errors instead of silently collapsing repeated rows.
- `test_every_collection_schema_declares_order_or_membership`,
  `test_every_collection_field_has_canonical_container_semantics` and
  `test_every_public_collection_argument_preserves_its_declared_semantics`:
  every nonmapping schema declares its kind and uses its canonical output
  container without dropping ordered elements.
- `test_membership_months_collapse_equivalent_month_encodings`,
  `test_membership_fields_contain_only_months_or_canonical_flags` and
  `test_membership_numeric_aliases_are_rejected_not_collapsed`: membership
  normalization preserves calendar meaning and rejects undeclared aliases.

`tests/test_track_b_gross_benefits_fix_round_15_receivers.py` executes the
receiver/argument-before-hooks invariant with
`test_review_four_layer_getter_rejects_receiver_before_any_hook` and the
Hypothesis `test_every_public_reader_rejects_foreign_receiver_without_hooks`.
`test_evaluator_accepts_precomputed_genuine_result_with_declared_metadata`
and `test_evaluator_counts_reraised_genuine_refusal_with_its_own_reason`
pin both genuine-precomputed composition behaviors. These boundary
properties supplement, rather than replace, the statutory invariants below.

## Insured status at death

Only a `SURVIVOR` record accepts `insured_at_death`. The caller declares the
worker's status on `WorkerRecord` or directly on `RecordState`. G checks the
declaration against every beneficiary's role.

| Role on the death record | Status the worker needed at death | Authority |
|---|---|---|
| `WIDOW`, `SURVIVING_DIVORCED_SPOUSE`, `DISABLED_WIDOW`, `DISABLED_SURVIVING_DIVORCED_SPOUSE`, `PARENT` | Fully insured | 42 U.S.C. 402(e)(1), (f)(1), (h)(1); 20 CFR 404.335, 404.336, 404.370; POMS RS 00301.101 |
| `CHILD`, `MOTHER_FATHER` | Fully or currently insured | 42 U.S.C. 402(d)(1), (g)(1); 20 CFR 404.339, 404.340, and 404.350 with 404.101(a); POMS RS 00301.101 |

20 CFR 404.350 sets the insured-status condition for a child's benefit
on the earnings record of "an insured person". Under 20 CFR 404.101(a),
if the worker was neither fully nor currently insured, SSA pays no
benefits on that record. The tests quote the captured rules.

If any role requires full insurance, G applies the following rule.

| Declaration | What G does |
|---|---|
| `FULLY` | G computes benefits if no other refusal applies. |
| `CURRENTLY_ONLY` | G raises `InvalidFamilyInput` and names the role and its requirement. |
| `None` | For an otherwise valid family, G refuses with `INSURED_STATUS_AT_DEATH_UNDECLARED`, names the role and keeps the row and weight. |

For these roles, `FULLY` is the only declaration under which the family
can be valid. An input invalid under `FULLY` is therefore an input error
whatever the record declares. Three checks follow this rule: G's checks
of the family's inputs, which run before any refusal; G's deduction
check; and RET's comparison with G's rates. When missing status would
stop the deduction check or the rate comparison, G or RET repeats that
computation with `FULLY` to check the inputs. If the repeated
computation succeeds or refuses coverage, the original missing-status
refusal stands. The savings-clause guard's checks of a callback's PIA
and month are outside the rule: the guard can make them only when the
callback returns benefits, so a missing-status refusal leaves them
unmade. A caller that needs them checks the record and month before
calling the guard.

Within a record year, RET requires every declared status for one
deceased worker to agree; a month with no declaration doesn't count as
disagreeing. If any month declares `CURRENTLY_ONLY`, RET also raises
`InvalidFamilyInput` for a widow(er)'s or disabled widow(er)'s benefit
in an entitled month that has no G context. Otherwise, RET takes the
supplied rates of a month with no G context as its baseline. It can
still require a G context to readjust benefits after a deduction.

A family with only `CHILD` or `MOTHER_FATHER` claims needs no declaration.
Either status gives the same amounts. A widow(er) who qualifies through
care of the worker's child can claim as `MOTHER_FATHER` when the worker
had only current insurance.

G checks all inputs before any refusal. It rejects a declaration on a
living worker's record and any contradiction between status and role.
After household checks, G applies the record refusals in order of
eligibility year, record conditions, initial DIB entitlement and any
remaining deferred refusal. It then checks for missing insured status
before any family refusal, including `PARENT_BENEFIT`.

## What it computes, in statutory order

For one worker's record and one benefit month:

1. **Family maximum.**
   - Retirement and survivor records use 403(a)(1)-(2). The three bend points
     are $230, $332 and $433 times NAWI(year - 2) / NAWI(1977), rounded to the
     nearest dollar with 50-cent ties up (215(a)(1)(B)(iii)).
   - The rates are 150, 272, 134 and 175 percent of the PIA for the year of
     first eligibility, before COLAs (RS 00615.736A.1). The total is floored to
     the dime.
   - Disability records use 403(a)(6) when initial DIB entitlement came after
     June 1980 (RS 00615.740-.742). The maximum is min(max(85% AIME, PIA),
     150% PIA).
   - 403(a)(6) itself states no rounding. The disability maximum is floored to
     the dime; the source is below, under "Disability-maximum rounding".
   - COLAs then raise the PIA and the maximum alike, dime-floored after each
     increase (215(i)(2)(A)(ii)).
2. **Original benefits (OB).**
   - Spouse 1/2; child 1/2, or 3/4 after the worker's death; widow(er) 100
     percent; mother or father 3/4. Each OB is dime-floored.
   - A widow(er)'s OB uses the PIA as determined under 202(e)(2)(B)-(C): the
     windexed PIA, or the PIA deemed equal to the deceased's credit-increased
     benefit.
3. **Reduction for the maximum** (403(a)(4); RS 00615.756).
   - Each OB is scaled by available / total OB and dime-floored. No share can
     exceed its OB.
   - In a life case the worker's PIA is deducted from the maximum first. The
     deduction is the PIA, never the credit-increased benefit (RS 00615.695).
   - Divorced spouses and surviving divorced spouses, disabled ones
     included, are paid outside the maximum. Everyone else is computed as if
     they were not entitled
     (403(a)(3)(C); RS 00615.680-.682).
4. **Dual-entitlement redistribution** (RS 00615.768, the Parisi rule).
   - This applies to benefits payable for October 1999 or later.
   - Other auxiliaries are reduced only by what a dually entitled beneficiary
     is actually paid before age reduction. The rest of the maximum is
     redistributed to them, capped at each OB.
   - If every beneficiary subject to the maximum is dually entitled, the rule
     is disregarded.
5. **Age reductions after the maximum** (RS 00615.210, .754A.1, .301B.1.c).
   - Spouse: exact 1/144 per month for 36 months, then 1/240 per month,
     dime-floored (RS 00615.201).
   - Widow(er): the 28.5 percent maximum spread over the reduction period, with
     the reduction amount rounded *up* to the dime (RS 00615.301).
   - The widow(er) period is one of 60, 62, ..., 84 months, even without a
     birth cohort. A known cohort fixes exactly one of those periods
     (RS 00615.301B.2).
   - The RIB-LIM applies next (402(e)(2)(D); RS 00615.320).
   - A widow(er) with an entitled child in care receives at least what a
     mother or father would receive after the maximum, when that is larger
     (RS 00615.340; .010). The comparison uses the mother/father 75-percent
     OB under 202(g)(2), its maximum share and any settled dual-entitlement
     redistribution; the actual widow's own-benefit offset follows. After a
     deduction the comparison takes the month's events and households
     (402(q)(5)(D); RS 00615.340), and a partial deduction refuses where it
     can change the rate. The comparison replaces only that caregiver's
     entitlement, so another caregiver keeps its care facts and its own
     minimum there.
6. **Dual entitlement** (402(k)(3)(A)). The auxiliary benefit is reduced, but
   not below zero, by the own benefit after 402(q).
   - An aged spouse entitled to the own benefit in or before the spouse
     benefit's first month uses method C (402(q)(3)(B)/(C); RS 00615.250).
     Only the excess over the own PIA takes the spouse reduction. Delayed
     credits on the own RIB follow RS 00615.694.
   - A spouse entitled first, with the RIB later, uses method B
     (RS 00615.240). The spouse benefit keeps its 402(q)(1) reduction and is
     paid in excess of the RIB.
   - The caller must say which came first (`own_benefit_first`) for every
     dually entitled aged spouse or divorced spouse. Current-care divorced
     spouses with own RIB do not require this order. There is no default
     for aged methods: in the
     RS 00615.240 example the two methods pay $250.00 and $262.50.
   - Supported widow(er)s use method B: both benefits are reduced
     independently (402(q)(3)(E); RS 00615.020A.3). G's own-RIB widow
     support begins at cohort 1929, a deliberately narrower implementation
     boundary than the source's January 2, 1928 boundary; see below.
   - A spouse with a child in care is never reduced for age (402(q)(5)(A)(ii))
     and is paid the excess over the reduced RIB (RS 00615.020A.3 note).
     RS 00615.010/.201A.2 explicitly include a divorced spouse with current
     care; that spouse keeps its 403(a)(3)(C) outside-maximum status.
   - A spouse is not entitled when the own PIA is at least half the worker's
     PIA (202(b)(1)(D)).
   - A widow(er) is not entitled when the own RIB is at least the deemed PIA
     (202(e)(1)(D)).
   - A mother or father is not entitled when the own RIB is at least 3/4 of
     the PIA (202(g)(1)(C)).
7. **Monthly family payment.** Amounts stay exact dime multiples. 215(g) rounds
   each monthly benefit down to a dollar. "Gross" means before 203(b)
   earnings-test deductions and the 1840(a)(1) Medicare premium.

All arithmetic uses exact fractions: SSA's instruction is that decimal
equivalents "often" give an answer 10 cents lower (RS 00615.005B). Statutory
rates are cross-checked against the repository's policyengine-us bundle and
then used as exact fractions. NAWI, full retirement ages and the 402(w)
credit schedule come from that bundle.

## Why G reimplements the worker and auxiliary arithmetic

Design §6 suggests reusing the existing worker and auxiliary primitives in
`ss/benefits.py`. G does not: it recomputes the 402(q) reductions, the
402(w) credits and the auxiliary shares in exact fractions. The reasons:

- **POMS requires exact computation.** RS 00615.005B tells SSA staff to use
  the fraction, not its decimal equivalent, because the decimal "often"
  lands 10 cents lower. `ss/benefits.py` works in floats over
  policyengine-us's stored decimals (`0.00555556` for 5/9 of 1 percent).
- **The float path lands a dime low in 3.46 percent of cells.**
  `test_float_ledger_dime_errors_counted_exhaustively` covers every PIA
  from $0.10 to $557.20 by dime with 1-60 reduction months: 334,320 cells.
  `floor_to_dime` over `early_reduction` lands a dime low in 11,572 of
  them and never high. POMS's $802.80 example is low in the wider one-off
  count; it is outside the 334,320-cell ledger's PIA range.
- **The sealed oracle keeps its legacy delayed-credit cap.**
  `ss.benefits.delayed_credit` remains byte-identical because the
  first-estimates birth-evidence source seal binds it to the reviewed
  implementation. Its standard bundle limits credits to 48 months, which
  is short for births 1917–1942. The sibling
  `ss/statutory_delayed_credit.py` uses the full `840 - FRA` window and
  agrees with G over that whole window. G retains exact fractions and its
  validation of increment months; the new float function truncates claims
  after 70. `DelayedCreditWindow` names the statutory and sealed legacy
  conventions explicitly.
- **Its survivor path has one reduction period per parameter bundle.** The
  default spreads the widow(er) reduction over 84 months, exact only for
  survivors born 1962 or later (`ss/params.py`). G takes each widow(er)'s
  period as an input, and `widow_reduction_period_months` implements the
  RS 00615.301B.2 birth-date table.

The differential tests keep these implementations aligned over their
shared surfaces. The reduction fractions, `spousal_benefit` and
`widow_benefit` in `ss/benefits.py` agree with G within documented rounding.
Its sealed delayed-credit function agrees through `min(48, window)`;
the new statutory float function agrees over the whole FRA-to-70 window,
including months past 48 for births 1917–1942 (#494). A named pin preserves
the sealed legacy result rather than treating that retained convention as
an open bug. These are invariant 10 below.

Reading taken (October 23, 2026), logged as
`us:oasdi-reduction-exact-fractions`: this is not a conflict between
sources. Act 202(q)(1) states the reductions as fractions ("5/9 of 1
percent", "25/36 of 1 percent", "19/40 of 1 percent"), and RS 00615.005B
says "only fractions can be used when computing reduced benefits". The
design's §6 suggestion to reuse the float primitives was a design
preference, not a source; the law requires the exact arithmetic, and the
float oracle stays a differential.

## Delayed credits

402(w)(2)(A) counts increment months from the month of attaining full
retirement age to the month before attaining 70. So a cohort can earn at
most `840 - FRA` months.

- The window is 60 months for births 1917-1937 (FRA 65), and 58 down to 50
  months for 1938-1942. It is 48 for 1943-1954, 46 down to 38 for
  1955-1959, and 36 from 1960. These are the windows under the 416(l)
  schedule. A schedule with a higher FRA shortens the window (next section).
- `test_delayed_credit_window_matches_the_poms_chart_for_every_cohort`
  reads the RS 00615.692E chart from its capture. For every birth year from
  1917 to 1960 it checks the FRA, the monthly rate, the window, and that G
  accepts the whole window and rejects one month more.
- More months than the window is `InvalidFamilyInput`, wherever the months
  enter: `worker_age_adjusted`, an `OwnBenefit`, a `WorkerRecord` (checked by
  `record_state`), or a `RecordState` given directly (checked by
  `family_benefits`).
- The bundle's `max_delayed_months` (policyengine-us `max_delayed_years: 4`,
  so 48) is not used. It is short for births 1917-1942, and the FRA-to-70
  window bounds every later cohort anyway. The new
  `ss.statutory_delayed_credit.delayed_credit` also ignores it. The sealed
  `ss.benefits.delayed_credit` retains the captured bundle's cap by design.
  The statutory float function accepts months from FRA to entitlement, so
  a claim after 70 earns the window credit. G accepts already-counted
  increment months and rejects more than the window. Tests pin both input
  conventions and both named oracle conventions.
- Credits for births before 1917 are refused
  (`delayed_credits_born_before_1917`). 402(w)(6)(A) gives 1/12 of 1 percent a month to a person first eligible
  before 1979. The bundle, like policyengine-us, starts its schedule at 3
  percent a year. RS 00615.692E also shows windows past 60 months for
  births before 01/02/1914. Retired workers on in-scope records are
  unaffected, because eligibility from 1983 implies a birth after 1917. A
  spouse's own RIB can reach the refusal.
- Birth years follow SSA's bands, which run from January 2 to January 1. A
  person born on January 1 takes the previous year.

## Limits on the retirement age and months early

G reads each cohort's full retirement age (FRA) from
`SSAParameters.fra_months_by_birth_year`. The schedule can hold today's law or
a law with an FRA of up to 70.

| Constant | Months | Source | What it bounds |
|---|---|---|---|
| `_MAX_FRA_MONTHS` | 840 (age 70) | Delayed credits stop before the month of attaining 70 (402(w)(2)(A)) | Every FRA in the schedule |
| `_MAX_REDUCTION_MONTHS` | 96 = 840 − 744 | Derived: age 70 less age 62, the earliest entitlement (20 CFR 404.310(a), .330(c), .331(d)); 402(q)(6) ends the period before the FRA month | A worker's or spouse's months early in a declaration with a birth year |
| `_MAX_UNDATED_REDUCTION_MONTHS` | 60 | Today's longest FRA, 67, less 62 | A worker's or spouse's months early without a birth year, under every schedule |
| `_MAX_BRACKET_MONTHS` | 60 | A range check; `statutory_rates` requires 36 (402(q)(9)(A)) | `worker_bracket_months` and `spouse_bracket_months` in `StatutoryRates` |
| `_MAX_DELAYED_CREDIT_MONTHS` | 84 | The longest window on the RS 00615.692E chart (births before 02/02/12, FRA 65) | Delayed-credit months before the cohort's window is known |
| `_SURVIVOR_PERIODS` | 60, 62, ..., 84 | RS 00615.301B.2 | A widow(er)'s reduction period |

**The person's own FRA decides.** With a birth year, months early can't exceed
the cohort's FRA less 744. That is 60 for an FRA of 67, 84 for 69 and 96 for 70.
More is `InvalidFamilyInput`. If the record also holds a birth year before the
first one in the schedule, the `KeyError` for that year can come first.
402(q)(9)(A) reduces the benefit by "five-twelfths of 1 percent for any
additional months" after the first 36, so the rates need no change. At a PIA of
$1,000, a claim at 62 pays:

| FRA | Months early | Worker | Spouse, from an original benefit of $500 |
|---|---|---|---|
| 67 | 60 | $700 | $325 |
| 69 | 84 | $600 | $275 |
| 70 | 96 | $550 | $250 |

**Constructors read no parameters.** `OwnBenefit`, `WorkerRecord` and a spouse's
`Beneficiary` accept up to 96 months with a birth year and 60 without. Each
function that computes from them applies the cohort's limit before any coverage
refusal or payment. `check_household_records` can do without the parameters. It
then takes at most 60 months early from a worker or spouse, so a household with
more needs them. In both cases it raises that input error before it
refuses a household. It doesn't check a widow(er)'s months.

**An own benefit needs its own birth year above 60 months.** A spouse's
`Beneficiary` can take the year from its own benefit. The reverse fails, because
the own benefit's constructor runs before the spouse's year can reach it. A year
that only the person's worker record holds comes too late for either one.
Positive delayed credits already work this way.

**Three functions take an optional birth year.** `worker_reduction_fraction`,
`spouse_reduction_fraction` and `spouse_age_reduced` accept `birth_year`. Without
one, their limit is 60.

**Delayed credits.** The window is 12 months at an FRA of 69 and zero at 70. The
lowest FRA that G accepts is 756 months, so no schedule gives a window longer
than 84.

**What the code keeps at today's ages.** Retirement eligibility still starts no
later than the year of attaining 62. A widow(er)'s period still comes from the
date of birth, in G and in R3, and is 60 to 84 months long. The Act ends it at the
retirement age as well (402(q)(6)(B)). So the widow(er)s' amounts hold only under a
law that leaves survivors' retirement ages as they are. A law that raises them
needs a change here first: today a longer period is an input error.
`insured_status.py` has today's ages written into its code. Under a higher FRA it
rejects a period of disability or a disability benefit that falls between today's
age and the higher one, and it ends the date last insured by today's age. The
earnings test uses the old-age FRA for every role, survivors included
(203(f)(9); RS 02501.021B.3; 20 CFR 404.435(a)(3)). It never charges the own
earnings of a widow(er) entitled before 60 (203(f)(1)(D)). R2 reads that from
the declared type, so the caller keeps `DWB` until the old-age FRA, also after
the survivor FRA. A higher old-age FRA makes that stretch longer. The
disabled role can't hold such a person if no reduction month is left at the
survivor FRA; the R2 note says what to do then. When a G context gives the
birth year, R2 checks the declared FRA month against the schedule.

`test_track_b_gross_benefits_retirement_age_limits.py` lists every function that
takes months early. It checks each worker's or spouse's function that also takes
parameters at FRAs of 67, 69 and 70.

`GROSS_BENEFITS_VERSION` becomes `track-b-g-v4`, because G now computes families
whose FRA is above 67.

## Disability-maximum rounding

403(a)(6) states no rounding for the disability maximum. G floors it to the
dime on two sources, both in the Social Security Bulletin 75(3) capture:

- the rules paragraph: "The final amount is rounded to the next lowest ten
  cents";
- the Table 2 note: amounts "would actually be rounded down to the nearest
  dime".

After that, 215(i)(2)(A)(ii) floors every COLA increase of the maximum to the
dime. The captured POMS sections on the disability maximum (RS 00615.740 and
.742) say nothing about rounding. Both quotes are pinned by
`test_worked_example_figures_are_quoted_from_the_captures`.

Reading taken (October 23, 2026), logged as
`us:oasdi-disability-family-maximum-rounding`: floor to the dime. The Act's
403(a)(6) and 20 CFR 404.403(d-1) are silent, so nothing in a statute or
regulation competes. The Act rounds the regular maximum "to the next lower
multiple of $0.10" (403(a)(2)) and dime-floors every later increase of this
maximum (215(i)(2)(A)(ii)), so an undimed initial maximum would be the only
one of its kind; SSA's own description, the Bulletin, floors it. Where the
statute is silent, P1 lets the agency's published reading fill the gap.
A blind adjudication preferred leaving the maximum unrounded, reading the
contrast with 403(a)(1) and 20 CFR 404.403(c) as deliberate. The stakes
are a few dimes a month per auxiliary and arise only after COLAs: three
successive 5 percent COLAs on PIA $1,000.10 and AIME $1,701 pay children
$515.80 against $516.00. The published agency reading is kept.

## Households and the entry point

A family that draws on more than one record cannot be computed one record
at a time. `household_benefits` computes every record together;
`household_month_outcome` adds one monthly guard per record. Both use the
household checks exposed by `check_household_records`, validating all
family inputs before coverage refusals. The household checks do three things:

- A child entitled on two or more records raises `combined_family_maximum`,
  because 403(a)(3)(A) may combine the maximums (RS 00615.770).
- Anyone else entitled as an auxiliary or survivor on two or more records
  raises `multiple_auxiliary_records` (RS 00615.768A).
- A living worker who is also an auxiliary on another record must declare
  that record's RIB or DIB as `own_benefit`. The check compares kind, PIA,
  reduction months, credits and every supplied birth year. One person has
  one cohort across their worker record and all beneficiary rows
  (402(q)(6); RS 00615.003/.010). A known year is carried into immutable
  copies of every occurrence before family validation and calculation;
  missing duplicate metadata does not erase it. `RecordState.worker_birth_year`
  preserves the insured person's cohort for every record kind, including
  an eligible worker who has not claimed. Own-benefit entitlement determines
  whether a RIB or DIB must be declared; it does not determine whether the
  person's known cohort constrains another record. A mismatch, a worker with
  two records, or a deceased worker entered as a beneficiary raises
  `InvalidFamilyInput`.

`family_benefits` computes a single record only when the caller passes
`standalone=True`. That is the caller's statement that no beneficiary is
entitled on another record, and that a worker who is an auxiliary elsewhere
has declared that benefit. It is meant for SSA's single-record examples and
tests. Without it the call is a `TypeError`, and `standalone=False` is a
`ValueError` that names `household_benefits`. So "never default to
single-worker cases" holds at the API: a one-record computation happens only
by declaration.

Input errors are raised before any coverage refusal, in the household and
in every record's family. Input errors include:

- delayed-credit months past 70;
- a worker's or spouse's months early beyond the cohort's FRA less 744, or
  beyond 60 without a birth year;
- a missing entitlement order;
- a payment month before the record's eligibility year or first DIB
  entitlement;
- a duplicate beneficiary id;
- a role the record cannot have;
- a widow(er) reduction period outside 60, 62, ..., 84, or a period that
  differs from a known cohort;
- conflicting worker-record/beneficiary/own-benefit birth years, or reduction
  months outside the one cohort known from any record (402(q)(6);
  RS 00615.003/.010);
- `child_in_care` that does not name an entitled child on this record for
  the payment month.

This ordering means that `evaluate_family` never counts as a coverage gap a row
that `family_benefits` or `household_benefits` rejects. `check_household_records`
doesn't run the family checks, such as the limit on delayed credits or a
widow(er)'s period, so its refusal can come before those errors. Without
parameters it holds each worker and spouse to 60 months early, also in a cohort
with a lower limit. `InvalidFamilyInput` propagates out of
`evaluate_family` by design. The aggregate stops, with no outcome to drop or
half-count, and a household with one bad record returns nothing at all.

## 403(a)(5)

The statute (captured in `ssa_act_203`) applies when two or more persons are
entitled for a month, the maximum applies to their benefits, and the PIA is
increased for the following month. That month's total is then treated as
increased by the smallest amount that keeps the total "for any such
subsequent month" from falling below it. Both totals are after 403(a) and
402(q). The guarantee is not limited to the next month. RS 00615.801B.2
adds that a saving clause, once established, "will continue in effect
until the table or formula maximum becomes larger", and may become payable
again.

The following describes the explicit `LITERAL_REFUSAL` alternative retained
from G v2. The default is now `SSA_OPERATIONAL`, implementing d1338 and the
RS 00630.400 procedures detailed in "Operational saving clause, October 23,
2026" below. `SavingsClauseGuard` carries the chosen reading across one
record's months:

- **It protects the total of a qualifying month.** A qualifying month has
  two or more persons entitled, a binding maximum, and a higher PIA the next
  month. The highest protected total is carried forward. RS 00630.400
  states SSA's version of this condition as "Benefits for that month are
  reduced for the MAX" (its 1972 Family Payment Saving Clause).
- **It refuses any later governed month whose total falls below the protected total**
  (`savings_clause_403a5`), whether or not the PIA rose into it. It also
  refuses every later governed month after that one, because the clause stays in
  effect.
- **It refuses every later governed month once a protected total may exist that G
  cannot see** (`savings_clause_history_unknown`). That covers:
  - a path that does not start at the record's first month of entitlement;
  - a month G refused for another reason while a protected total was in
    force;
  - a refused month followed by a PIA increase, or given without its PIA.
- **It computes a month in which nobody is subject to the maximum.**
  403(a)(4) decreases only benefits other than the worker's own, so there is
  nothing to raise. Such a month's total still counts. If it is below the
  protected total, the clause takes effect for later months.

Each refused month is a `FamilyOutcome` with its reason, so it stays in every
denominator. The review's counterexample is the unit test
`test_savings_clause_protects_every_later_month_not_just_the_next`:

1. November: $1,000 PIA and two children at $250, total $1,500.00.
2. December: a 2.5 percent COLA. PIA $1,025.00, maximum $1,537.50, children
   at $256.20, total $1,537.40.
3. January: no PIA increase. An aged spouse reduced for 60 months joins.
   Children at $170.80 and the spouse at $111.00, total $1,477.60.

A check of consecutive months alone passes both pairs. The guard refuses
January and every month after it. Two property tests restate the contract
independently:

- `test_savings_clause_guard_along_month_paths` runs random paths of COLAs,
  arrivals and departures.
- `test_a_reduced_joiner_after_a_cola_is_refused_iff_the_total_falls`
  generalizes the counterexample.

With the statutory maximum, a COLA can trip the guard even for families
that are not dually entitled. A COLA raises the maximum by at least as many
dimes as the PIA, so the room left for auxiliaries never shrinks. The
separately dime-rounded proportional shares need not have a monotone sum
(215(i)(2)(A)(ii); 403(a)(4); POMS RS 00615.756). The property
`test_formula_maximum_colas_preserve_available_room_and_guard_contract`
checks the available room and the actual 403(a)(5) contract: a qualifying
PIA increase followed by a lower total is refused, with its full row and
weight retained; otherwise the month is admitted. Its survivor generator
includes parents.

**Known over-refusals.** Each is conservative and inflates the unsupported
rate:

- **Any fall after any protected month, at any later time.** A beneficiary
  leaving six months after a December COLA triggers refusal of every later
  governed month on the record, including a widow month the next year. In
  `test_known_over_refusal_a_beneficiary_leaves_in_a_cola_month`, two of
  three children leave in December and the total falls from $1,750.00 to
  $1,537.50. G refuses December. No captured source says whether a change of
  membership triggers the clause.
- **A month in which the maximum does not bind.** 403(a)(4) only decreases
  benefits, so on the statute's text a larger maximum changes nothing there.
  But SSA's procedure in RS 00630.400 divides the protected payment among
  the auxiliaries without mentioning the OB cap.
- **Every governed month after a refused month** while a protected total is in force.
- **Every governed month of a path with unknown history.** A simulation that starts
  with families already on the rolls must either reconstruct each record
  from its first month of entitlement or accept these refusals.

RS 00630.400's summary also requires "at least one beneficiary is reduced for
age". G does not require it, which can only add refusals.

Reading taken by Max, ruling d1338 (2026-10-12), logged as
`us:oasdi-family-maximum-saving-clause`: SSA's operational reading is the
default and the literal one stays selectable as `LITERAL_REFUSAL`. The
literal 203(a)(5) guarantee that totals "for any such subsequent month will
not be less" reaches later composition changes. RS 00630.400's operational
condition instead states "Total family payment is less after the PIA
increase than it was before." Its additional condition is "Benefits for
that month are reduced for the MAX and at least one beneficiary is reduced
for age;". In the invented three-child case above, two children leaving in
the COLA month lowers the total from $1,750.00 to $1,537.50. The literal
reading refuses; the operational reading admits that $1,537.50 total when
no beneficiary is reduced for age. "Operational saving clause, October 23,
2026" below implements the default.

## Supported and refused configurations

| Record | Supported beneficiaries |
| --- | --- |
| Retirement (living worker on RIB, with any reduction or credits) | Aged spouse, spouse with child in care, divorced spouse with settled current care or aged history, child |
| Disability (worker on DIB, entitled after June 1980) | The same |
| Survivor | Mother or father and child under either status. With `FULLY`, also aged widow(er), surviving divorced spouse, a disabled one of either from January 1984, and one or two parents |
| Retirement, eligible living worker not entitled (from January 1985) | Independently entitled divorced spouses only; no worker payment |

These role families are supported when inputs are valid and none of the
refusals below applies. Invalid inputs raise `InvalidFamilyInput` before
coverage refusals. Valid unsupported configurations raise
`FamilyConfigurationUnsupported` (code `FAMILY_CONFIG_UNSUPPORTED`, design §7).
G never falls back to a single-worker computation.

| Reason | Trigger |
| --- | --- |
| `eligibility_before_1983` | Pre-June-1982 maximums rounded up (RS 00615.736B.3); pre-1979 table maximums |
| `insured_status_at_death_undeclared` | A survivor record with no `insured_at_death` declaration and a `WIDOW`, `SURVIVING_DIVORCED_SPOUSE`, `DISABLED_WIDOW`, `DISABLED_SURVIVING_DIVORCED_SPOUSE` or `PARENT` claim |
| `payment_month_before_1983` | Months outside the post-May-1982 rounding rules |
| `di_entitlement_before_july_1980` | The pre-1980 disability maximum |
| `combined_family_maximum` | A child entitled on another record (403(a)(3)(A)), declared or found by the household check |
| `multiple_auxiliary_records` | Anyone else entitled as an auxiliary or survivor on two records (household check) |
| `deemed_or_putative_spouse` | 403(a)(3)(D) |
| `parent_benefit` | More than two declared parents, or the circular own-RIB entitlement interval for two potential parents (RS 00209.001/.015) |
| `disabled_widow_before_1984` | DWB payment months before January 1984 (RS 00615.310B.1/B.3) |
| `dib_guarantee_pia` | RS 00615.736B.2, .738 |
| `dib_after_reduced_rib` | 402(q)(2) |
| `workers_compensation_offset` | Section 224 |
| `government_pension_offset` | 202(k)(5), only benefit months through December 2023 |
| `administrative_finality` | Protected rates (RS 00615.754A.3) |
| `dual_entitlement_sequence` | A spouse's DIB after the spouse benefit (RS 00615.260), an aged widow(er) with DIB, an own-RIB widow(er) before G's cohort-1929 implementation boundary (the source's method-D boundary is January 2, 1928; RS 00615.010/.020B), or DWB with own RIB or DIB |
| `parisi_redistribution_ambiguous` | Own delayed credits, an actually limiting RIB-LIM after maximum and age reduction, or dual zero reached only after auxiliary age reduction remain unsettled by GN 02603.050A/C |
| `parisi_before_october_1999` | A binding maximum with dual entitlement before 10/99 |
| `sole_full_deduction_zero_dual_composition` | GN 02603.050 A.1's sole full permanent deduction and A.2's zero dual rate admit different subject payments depending on composition order; equal-payment cases compute |
| `care_minimum_partial_deduction` | A partial deduction beside a child-in-care widow(er), where the highest minimum the month can reach exceeds the computed rate. No capture carries a partial amount to the mother or father comparison (402(q)(5)(D); RS 00615.340) |
| `independently_entitled_divorced_spouse` | IEDS before January 1985 or a WEP-affected worker record before January 2024 (RS 00202.100) |
| `non_aime_formula_pia` | Old-start, special-minimum and frozen-minimum PIAs (RS 00615.740B.1) |
| `savings_clause_403a5` | Under explicit `LITERAL_REFUSAL`, a governed month whose total fell below a 403(a)(5) protected total, and every later governed month |
| `savings_clause_membership_change` | Membership changes at the first qualifying fall, or membership/record kind changes during carried operational protection; the capture supplies no successor protection rule |
| `savings_clause_rate_procedure` | An operational raise needs an uncaptured survivor/dual/deduction/reduced-auxiliary allocation, a simultaneous age-factor change or declining FMAX prevents causal attribution, or the protected rate exceeds OB; the captured procedure does not settle these payments |
| `savings_clause_history_unknown` | A month for which a protected total G cannot see may exist (a path not started at entitlement, or a month G did not compute) |
| `widow_drc_savings_clause` | A May 1978 beneficiary protected from widow(er) deceased-worker DRC reductions (RS 00615.712) |
| `widow_drc_savings_clause_history_unknown` | A widow(er) subject to the maximum has an OB that may include deceased-worker delayed credits, another beneficiary is subject to the maximum, and neither an explicit exclusion nor complete first-ever DIB history rules out May 1978 protection (RS 00615.712; .736B.2b) |
| `widow_child_in_care_unknown` | A widow(er), including a disabled widow(er) or surviving divorced spouse, and an entitled child are on the record without a current-month care attestation (RS 00615.340; .010) |
| `divorced_spouse_child_in_care_unknown` | An entitled divorced spouse and an entitled child are on the record without a current-month care attestation (RS 00615.010/.201A.2) |
| `divorced_spouse_care_history` | Without current care, first-entitlement care is unknown or attested True, and continued exemption could change the settled auxiliary payable; different intermediate rates with identical payables are supported with a diagnostic note. Conversion and ARF history after care ends are outside this snapshot (202(k)(3)(A); RS 00615.201A.2; .010) |
| `delayed_credits_born_before_1917` | Delayed credits for births before 1917 (402(w)(6)(A)'s 1/12 of 1 percent) |
| `own_rib_history_before_1978` | A known own-RIB cohort before 1916, positive current PIA and positive reduction months: first entitlement could precede January 1978, and the historical reduction/PIA amounts needed by RS 00615.005C.2 are absent |
| `reduced_benefit_history_before_1978` | A reduced spouse or divorced spouse before cohort 1916, or widow(er), surviving divorced spouse or DWB before cohort 1928, whose missing pre-1978 reduction money history can change a payable, a maximum allocation or a savings-clause rate. The widow boundary includes possible earlier DWB and conversion at FRA (RS 00615.005C.2; .310A). Settled exceptions and the conservative DWB reading are detailed below |

`evaluate_family` and `count_family_outcomes` keep unsupported rows, whether
single records or households, in every denominator by reason and weight.
`weighted_record_total` and `weighted_mean_record_total` raise
`FamilyTargetBlocked` rather than drop them. Invalid inputs raise
`InvalidFamilyInput`. They are errors, not coverage gaps, and are never
absorbed as unsupported rows.

### Own-RIB reductions with pre-1978 entitlement history

RS 00615.005C.1 applies to "Initial Entitlement 1/78 or Later" and states:
"Subsequent higher PIAs or unreduced amounts (adjusted for family maximum
if necessary) are reduced by the original reduction factor (ORF)."
Its C.2 instead covers "Initial Entitlement Before 1/78" and computes
the new money amount of reduction from the new PIA, the current money
amount of reduction and the current PIA: `(NPIA or NUR) x CMAR / (CPIA or CUR)`.
The capture then directs: "The new money amount of reduction is subtracted
from the new PIA or the new unreduced rate to obtain the new monthly
benefit amount."

A cohort before 1916 could first receive RIB before January 1978. G's
inputs supply current PIA and reduction months after any ARF, rather than
first-entitlement date and the required money history. Even RF1 cannot
establish a late first entitlement. With a positive PIA and reduction,
these cohorts therefore raise `own_rib_history_before_1978` after all
input checks. A zero PIA or zero reduction does not require the missing
reduction amount. Cohorts from 1916 cannot first receive RIB before
January 1978; the existing current formula remains supported. If the
cohort is omitted, the scalar and family calculation retains its existing
current-formula domain; this does not validate an undated historical award.

The review's invented spouse has cohort 1912, own PIA $1,000 and RF1.
Previously G returned $994.40 without the historical inputs. It now
refuses, keeps the row and weight in every denominator, and blocks totals.
The captured text does not establish a replacement dollar amount, so no
historical payment is imputed. Changing the cohort to 1916, 1917 or 1935
keeps the supported $994.40 current-formula control. The new history tests
quote both instructions, exercise both cohort placements and all family
entry points, and compare the scalar calculation to an independent exact
fraction formula with zero tolerance. This implements a missing-input
coverage refusal and introduces no alternative statutory interpretation.

### Own-RIB widow support boundary

RS 00615.010 identifies "RIB After Reduced WIB (D then A) with date of birth
of 1/2/1928 or later" and directs: "Reduce the RIB in the usual manner
without regard to the WIB". RS 00615.020B specifies method D only when the
date of birth is "prior to 1/2/1928" for the stated widow-before-age-62
sequence. The statutory-source boundary is therefore January 2, 1928.

G retains cohort 1929 as its conservative implementation boundary to preserve
the previously validated support surface until sequence coverage is expanded
for cohort 1928. This is a known over-refusal, not a claim that the source
requires method D for cohort 1928. Birth years already denote SSA's
January 2-January 1 cohorts, so missing day-of-birth precision is not the
reason. No new statutory interpretation is selected.

The review's invented widow has survivor PIA and maximum of $1,000, own
RIB of $200 and no reductions or credits. Cohort 1928 remains refused as
`dual_entitlement_sequence`; changing only the cohort to 1929 admits own
$200.00 plus auxiliary $800.00 (whole dollars $200 and $800). The refusal
retains the 1928 row in every denominator instead of producing a zero
payment. `test_review_1928_widow_refusal_discloses_implementation_boundary`
pins an accurate diagnostic, the 1929 control pins the exact payments, and
`test_1928_source_boundary_is_quoted_from_captures` pins both source texts.

## Invariants (all executed as tests)

1. **The family maximum binds only where the statute says it does.** The
   worker's PIA plus every amount subject to the maximum never exceeds it.
   Only the worker's own delayed credits (RS 00615.695) and divorced
   beneficiaries (403(a)(3)(C)) fall outside. The worker's benefit never
   depends on the auxiliaries.
2. **Shares stay proportional.** Each share lies within one dime below OB x
   available / total OB. After a redistribution, the shares of beneficiaries
   who are not dually entitled are proportional to the pool and are never
   below their standard shares.
3. **Raising the PIA never lowers the family maximum.** This holds for the
   retirement/survivor formula and after COLAs, and for the disability maximum
   in both the PIA and the AIME. That maximum stays between the PIA and 150
   percent of the PIA.
4. **Adding an auxiliary who is not dually entitled never raises another
   beneficiary's rate, payment or total.** Adding a divorced beneficiary
   changes nothing for anyone else.
   - *Intended violation:* adding a dually entitled auxiliary can raise
     another's benefit under RS 00615.768E. The minimized counterexample is
     pinned as intended.
5. **Dual entitlement never leaves a person below their own benefit.** The
   auxiliary amount is never negative, and the person receives the larger of
   the own benefit and the age-adjusted auxiliary benefit.
6. **Unsupported configurations always raise**, including when injected
   anywhere in a valid family or shared between two records of a household,
   and the denominators always keep them. **Invalid inputs are never
   absorbed as refusals.** Delayed credits past 70, a record date after the
   payment month, or a duplicate id always raise `InvalidFamilyInput`, even
   with a refused beneficiary or record condition in the same family.
7. **Households are their records.** A household of unrelated records gives
   each record's own result, and its total is their sum.
8. **Results are deterministic and independent of beneficiary order.** Every
   amount is a dime multiple, and each whole-dollar payment is the floor of its
   amount.
9. **403(a)(5), explicit `LITERAL_REFUSAL` reading.** Along any month
   path that starts at entitlement:
   - an admitted month with anyone under the maximum is never below an
     earlier protected total, and never follows such a fall;
   - a refused month has someone under the maximum and a fall behind it;
   - a month with nobody under the maximum is always computed;
   - a path whose PIA never rises is never refused.
10. **Differentials.** The reduction fractions, `spousal_benefit` and
   `widow_benefit` in `ss/benefits.py` agree with G within their documented
   rounding. Its sealed legacy `delayed_credit` agrees with G through
   `min(48, window)` and keeps its 1935/60-month value of 0.24 by design.
   `ss/statutory_delayed_credit.py` agrees with G across the full statutory
   window for births from 1917, including months past 48. The scalar
   whole-window fraction differential uses PIA $2,400 to remove monetary
   rounding and has tolerance `1e-12`; G's arbitrary-dime-PIA monetary
   differential retains its one-dime tolerance. The sealed ledger's float path
   (`estimates.ledgers.floor_to_dime` over `early_reduction`) is never above
   G's exact amount, and never more than a dime below it.
11. **Delayed-credit windows.** For every cohort 1917-1960 on the RS
    00615.692E chart, the window is `840 - FRA` and the rate is the chart's.
    G accepts the whole window and rejects one month more.

12. **Widow cohort periods.** Every January 2-January 1 cohort fixes exactly
    one RS 00615.301B.2 period. Only 60, 62, ..., 84 are legal without a
    cohort. The primitives and both construction styles reject every other
    integer period, a conflicting cohort period or excess months before any
    refusal. Exact family payments equal the independent widow primitive
    with zero tolerance. Fix-round examples and Hypothesis tests execute
    every boundary cohort and the independent exact integer reference.
13. **Widow DRC protection.** Known RS 00615.712 protection and unknown
    history have distinct named refusals. Every refusal retains its row and
    weight and blocks totals; duplicate inputs raise first. Modern
    eligibility cannot hide known DIB by May 1978 or unknown prior DIB.
    First-ever DIB after May 1978 or an explicit no-protection attestation
    excludes the history refusal. Fix-round Hypothesis tests execute these
    rules, including the exact May/June boundary, in both construction
    styles.
14. **RIB-LIM scope.** A nonlimiting declaration has no effect on settled
    Parisi payments; equality is nonlimiting. Actually limiting cases retain
    refusals and denominators. Payment-review examples and Hypothesis
    properties execute equivalence, order independence and exact thresholds.
15. **Historical DIB scope.** Direct and built snapshots both refuse known
    initial DIB entitlement before July 1980. July is supported; impossible
    dates and duplicate members raise first. The payment-review differential
    and input-priority properties execute both entry styles.
16. **Registry tag truth.** Every binding/nonbinding tag matches at least one
    computed scenario in its example. Registry examples and Hypothesis
    tests reject false tags and preserve scenario order independence.
17. **Illustration compatibility.** All seven recorded G fields for every
    G-using household and month equal current G exactly. The unit
    compatibility module tests the finite set exhaustively and through
    Hypothesis; the artifact pin executes the proof before its one-file
    exclusion. This admits an invented-case regression only.
18. **Widow child-in-care minimum.** The widow's payable amount is the
    larger of its ordinary reduced amount and the mother/father comparison
    amount, with zero-tolerance differential, including settled dual
    offsets. A higher WIB is unchanged. Other beneficiaries keep their
    ordinary widow-family amounts. Subject totals remain within the
    maximum; an actual surviving-divorced payment remains outside it while
    its hypothetical 202(g) comparison is subject. Amounts remain
    nonnegative dimes, whole-dollar floors and
    sums remain exact, and results remain deterministic and independent of
    beneficiary order. Unknown care retains its row and weight and blocks
    aggregates; invalid named children raise before coverage refusals.
    Fix-round child-in-care examples and Hypothesis tests execute each rule.
19. **Divorced-spouse care.** Current care pays the unreduced spouse OB less
    the reduced own RIB, bounded between zero and OB. Changing auxiliary
    reduction months or own-RIB entitlement order does not change that
    payment. Adding the divorced spouse changes no worker or child amount,
    counts zero against the maximum, and preserves the subject-total cap.
    Amounts are exact dimes, record totals and individual whole-dollar
    floors add exactly, results are deterministic and independent of order.
    Unknown or protected first-entitlement care history that can change the
    auxiliary payable refuses; every row and weight remains in the denominator
    and both aggregates block. Malformed current-care references and history
    inputs raise before coverage refusals. The round-4 divorced-care examples
    and Hypothesis properties execute these rules, with exact differentials
    against the ordinary child-in-care spouse surface and both record
    construction styles.
    The round-5 property
    `test_property_care_history_refuses_exactly_when_payables_differ`
    additionally proves that refusal holds exactly when the ordinary and
    exempt payables differ. Equal payables remain supported even when
    intermediate rates differ; the note labels the ordinary intermediate
    rate as diagnostic and records the exempt alternative. Earlier notes
    survive that appended diagnostic, with every payment field unchanged;
    the round-6 `test_settled_care_history_appends_to_earlier_note` and
    `test_property_care_diagnostic_preserves_prior_note_and_payment`
    exercise this diagnostic invariant using an injected earlier note.
20. **One person, one cohort.** Supplying the cohort in the beneficiary
    field, the own-benefit field, the person's worker record, or any equal
    combination gives the same result or input error, except as the end of
    this rule says. Conflicting supplied cohorts raise before every
    refusal. That cohort bounds own-RIB and spouse reduction months at FRA
    minus 744, and fixes the widow auxiliary period. Validation and
    computation use immutable normalized copies, preserving caller inputs.
    The direct, built, household, evaluated and guarded entry points agree
    exactly; invalid input leaves all monthly guards unchanged. The round-5
    `test_review_rf37_is_invalid_before_any_refusal`, RF36 controls and
    Hypothesis `test_property_cohort_placement_has_identical_outcome`,
    `test_property_conflicting_cohorts_are_input_errors` and
    `test_property_own_only_cohort_fixes_widow_auxiliary_period` execute
    these identities and bounds. Own-RIB calculation also equals the
    independent worker primitive with zero tolerance. The round-6
    `test_property_household_cohort_placement_and_order_are_equivalent`
    tests all seven nonempty placements across the three sources, record
    order, unchanged caller inputs and exact refusal weights. Its
    `test_property_household_conflicts_precede_refusals` checks conflicting
    years before refusal and before either monthly guard advances. The
    round-6 RF36 control also equals explicitly annotated standalone
    records with zero tolerance. Auxiliary-only repeated people obey the
    same conflict rule under
    `test_property_auxiliary_only_cohort_conflicts_precede_record_refusals`;
    a shared spouse's RF36 preserves the multiple-record refusal and RF37
    is invalid in
    `test_auxiliary_only_shared_cohort_precedes_multiple_record_refusal`.
    This invariant holds independently of own-benefit entitlement and
    record kind. The round-7
    `test_review_unclaimed_worker_cohort_makes_rf37_invalid` and
    `test_unclaimed_worker_cohort_conflict_precedes_gpo` reject the
    unclaimed worker's RF37 and conflicting metadata before GPO or guard
    advancement. Its RF36 control pays $375.00 auxiliary and $1,375.00
    household total, or retains the GPO refusal with weight 7/3.
    `test_property_unclaimed_cohort_validation_is_order_independent`
    checks cohort propagation, exact equality with explicitly supplied
    cohorts, immutable inputs, record order and unchanged guards on errors.
    `test_property_unclaimed_builder_and_direct_cohorts_agree` compares
    both construction styles exactly;
    `test_property_record_builder_preserves_cohort_without_rib` covers
    every record kind independently of entitlement.
    `test_property_record_and_own_cohorts_reconcile_immutably` checks all
    metadata placements and conflicting years, and
    `test_property_unclaimed_cohort_conflicts_precede_refusals` exercises
    conflict priority across construction styles and record orders.
    Two inputs need the year in a given place. Above 60 months early, a
    spouse's `Beneficiary` needs it in its own field or in its own benefit.
    Above 60 months early or with delayed credits, an `OwnBenefit` or
    `WorkerRecord` needs the year itself.
21. **Historical own-RIB scope.** Positive reductions of a positive own
    PIA for known cohorts before 1916 always refuse with
    `own_rib_history_before_1978`; each row and weight remains in its
    denominator and aggregate totals block. Invalid reduction inputs
    raise first and leave monthly guards unchanged. A zero PIA or zero
    reduction stays supported, and cohorts from 1916 match the independent
    exact current formula with zero tolerance.
    `test_property_historical_reduction_refusal_preserves_denominators`
    and `test_property_1978_boundary_preserves_post_1977_formula` execute
    the coverage/denominator and arithmetic properties.
    `test_history_refusal_follows_all_family_input_errors` and the
    unreduced/zero-PIA controls execute their boundary cases. The former
    varies old cohorts and impossible auxiliary reduction months through
    Hypothesis while retaining the explicit 1912/RF37 control;
    `test_property_zero_pia_or_zero_reduction_needs_no_history` executes
    both supported exceptions across cohorts 1900-1915.

22. **Historical auxiliary scope.** Missing reduction-money history refuses
    for pre-1978-capable spouse, divorced-spouse and survivor cohorts when
    conservative bounds leave the payable, maximum allocation or protected
    pre-offset rate unsettled. Zero reductions and settled exceptions remain
    supported; the automatic DWB reduction has its explicit conservative
    interpretation below. `test_property_history_refusal_exactly_tracks_role_cohort_and_amount`
    executes every auxiliary role/cohort and preserves refusal denominators.
    `test_property_invalid_family_member_precedes_every_history_refusal`
    checks error priority and guards. The properties
    `test_property_zero_spousal_excess_survives_parisi_redistribution`,
    `test_property_current_divorced_care_exemption_settles_historical_rate`
    and `test_property_zero_rib_lim_settles_positive_outside_maximum_history`
    pin settled exceptions, using exact comparisons. The
    `test_settled_subject_payable_does_not_fabricate_savings_clause_rate`
    regression rejects hidden variation in a subject's protected rate.

23. **Schema-declared input validation precedes coverage.** Corrupting one public
    input field of a valid invented family with a wrong type or an invalid
    value raises `InvalidFamilyInput` at every applicable entry point.
    This includes exact enum classes, booleans distinct from integers,
    monetary values, dates, conditions, household metadata and public
    guard inputs.
    No outcome is returned, no row or weight enters a refusal denominator,
    caller inputs remain unchanged and every monthly guard retains its
    state. `test_review_malformed_inputs_precede_refusal_and_guard` pins
    the executed counterexamples.
    `test_malformed_catalog_covers_every_public_input_dataclass_field`
    checks the corruption catalog against dataclass fields, and
    `test_malformed_field_never_counts_or_advances_any_entry` applies its
    corruptions to Hypothesis-generated families across the direct,
    built, household, evaluated and guarded routes.
    `test_malformed_property_starts_from_supported_families` checks the
    valid seeds.
    `test_property_malformed_outcomes_never_compute_count_or_advance`
    checks outcome keys, weights and callables before a closure runs or a
    guard advances. Valid coverage refusals continue to retain their rows
    and weights as required by invariant 6.
24. **Refusal precedence is shared across entry points.** On identical
    valid inputs, direct and built snapshots and household entry points
    select the same refusal reason, including pre-1983 eligibility
    combined with record conditions. Record refusals use eligibility
    before 1983 first, then conditions in alphabetical value order, then
    historical DIB entitlement. Record order remains canonical at the
    household level. `test_review_pre_1983_refusal_precedence_matches_every_entry`,
    `test_property_all_single_record_entry_points_have_identical_outcomes`
    and `test_property_multi_record_entry_points_have_identical_outcomes`
    execute the regression and cross-entry differential with zero
    tolerance for reason codes and supported payment fields.

25. **Public object and helper closure.** Every public dataclass field and
    exported function argument is classified against `__all__`, dataclass
    fields and callable signatures. A single malformed type, wrong enum
    class, non-finite value or out-of-domain value raises
    `InvalidFamilyInput` before producing an object or outcome, contributing
    a row or weight, or changing a monthly guard. Public consumers also
    revalidate caller-supplied results and refusals. The Hypothesis tests
    `test_every_public_constructor_field_rejects_corruption` and
    `test_every_public_argument_rejects_corruption_before_output` execute
    the corruption catalog; `test_public_api_has_no_unclassified_name_field_or_argument`
    prevents additions escaping it. `test_public_argument_properties_start_from_valid_calls`
    verifies that every function's uncorrupted seeds remain valid.
    `test_parameter_field_corruption_preserves_guard_and_denominator`
    extends the property to supplied NAWI and delayed-credit series entries.
    `test_result_and_denominator_total_identities_reject_positive_corruption`
    checks result and denominator identities;
    `test_result_mappings_are_immutable_snapshots` checks mapping isolation.
    `test_guard_revalidates_entire_result_before_any_state_change` and
    `test_guard_revalidates_refusal_before_skipping` cover altered nested
    values, and `test_consumers_validate_all_rows_before_coverage` checks
    that an earlier valid refusal cannot mask a later malformed row.
26. **Citation containment.** Each registry citation resolves to headings
    present in its capture, and every quoted figure occurs within those
    section boundaries. `test_registry_cited_section_contains_every_published_figure`
    executes all 29 entries, `test_registry_unknown_sections_are_rejected`
    is the Hypothesis malformed-citation property, and
    `test_registry_other_parisi_example_figures_are_rejected` prevents a
    valid but wrong section from borrowing figures elsewhere in the capture.

## Worked examples reproduced exactly

| Source | Case |
| --- | --- |
| RS 00615.756 | $138.00 and $103.50 each, with 7 children (FMAX $862.60); the windexed widow and child, $260.70 / $189.20 |
| RS 00615.710 | Widow DRCs share the maximum: $404.20 / $295.70 |
| RS 00615.682 | $101.90 each; then the surviving divorced spouse at $145.70, outside the maximum, and children capped at $152.90 |
| RS 00615.768 | Examples 1 and 2 (the Parisi rule): $125.00 each; $30 / $270 |
| RS 00615.320 | RIB-LIM $350, with the $309.20 floor |
| RS 00615.340 | Example a: 64 reduction months, 71.5 percent raised to 75 percent for January-June 2005, then 71.5 percent from July. Example b: 16 months, about 92.9 percent unchanged. On the explicitly invented $1,000 scale these are $750.00/$715.00 and $928.70 (whole dollars $750/$715/$928) |
| RS 00615.240 | Spouse then RIB (method B): $450.00 spouse, $200.00 RIB, $250.00 paid as a spouse |
| RS 00615.694 | Spouse payment $290 after delayed credits on the own RIB |
| RS 00615.005, .101, .201, .301, .692 | $780.50 (not $780.40); every chart fraction; $819.60; $1,175; every RS 00615.692E cohort's maximum delayed-credit months |
| RS 00615.736 | Unrounded $659.02 / $647.89 / $625.23 / $759.238, and the pre-1982 round-up that is refused |
| RS 00605.900, .910 | All bend points and chart constants, 1979-2026 |
| OACT family maximum | 2026 bend points from NAWI(2024) |
| SSB 75(3) | Tables 1, 2, A-1, A-2 (dollar presentation rounding); A-2 also as a two-record household ($1,900) |

## Findings recorded along the way

- **Source erratum.** RS 00605.910 prints `899.52` for 1981's third constant.
  The statute gives `889.52`, and RS 00615.736's 1981 example agrees with the
  statute. The test pins both figures.
- **The sealed ledger's float path lands a dime low about 3.5 percent of the
  time.** `ss.benefits.early_reduction` uses policyengine-us's decimals
  `0.00555556` and `0.00416667`. `estimates.ledgers.floor_to_dime` applied to
  that product can therefore only land low. Over every PIA from $0.10 to
  $557.20 by dime and 1-60 reduction months (334,320 cells), it lands a dime
  low in 11,572 cells (3.46 percent) and never high. A test pins these
  counts. Over PIAs to $4,500.00 (2,700,000 cells) the count is 94,530
  (3.50 percent); that wider figure comes from a one-off script, not a test.
  POMS's own example is low in that wider one-off count, outside the
  334,320-cell ledger ($802.80 over 5 months gives $780.40, not $780.50).
  G uses exact fractions and pins this example. The
  sealed ledger is not edited here.
- **No Axiom differential yet.** rulespec-us at `83abd9ece` (origin/main,
  2026-09-29) has no `us/statutes/42/403` encoding. Its 402(a)/(q)/(w) and
  415(a)/(b)/(i) encodings do not cover the maximum. Per d515 the
  differential waits for a pinned rule and stays diagnostic when it comes.
- **Capture integrity.** Three POMS captures (RS 00605.900, RS 00615.756 and
  .768) were re-fetched on 2026-09-29 and matched their manifest SHA-256
  byte for byte. Every Bulletin figure the tests quote was found on the live
  page the same day.
- **Review round 1 (g-r1).** The review found two medium issues. First,
  legal delayed-credit months were refused under a 48-month cap, and
  impossible ones were accepted. Second, the 403(a)(5) detector compared
  only consecutive months. It also found four low issues:
  - the pre-1917 credit rate;
  - a silent default for the spouse entitlement order;
  - a public single-record entry point;
  - no check of record dates against the payment month.

  All six are fixed above, each pinned by a test written to fail first.
  RS 00615.801 and RS 00630.400 were captured on 2026-09-30, and 402(w)(2)
  and (w)(6) were added to the LII excerpts from a body that matched the
  pinned SHA-256.
- **Statutory delayed-credit convention #494 (2026-10-11).**
  `ss/statutory_delayed_credit.py` credits every month from FRA to the
  month before 70, beside the unchanged sealed oracle. A 1935 birth
  entitled at 70 agrees with G at 30 percent of PIA under `STATUTORY` and
  retains 24 percent under `LEGACY_48_MONTH_CAP`. The statutory table and
  full-window differentials are described in `track_b_494_delayed_credit.md`.
  The erratum audits registered-result reachability; those results stand
  under their registered legacy convention. A later registered rerun must
  select `DelayedCreditWindow.STATUTORY` explicitly and state that choice.

## Not in scope

- RET deductions and their ordering against the maximum (403(a)(4) first
  sentence) are R2's.
- ARF and recomputation are R3's.
- Divorced-spouse conversion and ARF history after care ends are outside
  this snapshot. Unknown or protected first-entitlement care history that
  changes the auxiliary payable raises `divorced_spouse_care_history`
  (RS 00615.201A.2; .010).
- Monthly timing and event journals are I's. For 403(a)(5), I must feed
  every month of each record, from its first month of entitlement, to one
  `SavingsClauseGuard`, and keep the guard's refusals in its denominators.
- No population, behavioral or forecast claim is admitted.
- `engine/loop.py`, `engine/steps.py`, `gates.yaml` and committed `runs/` are
  untouched.


## Conformance review of October 11, 2026

Input checks precede coverage refusals for both direct `RecordState` inputs
and `WorkerRecord` inputs built inside `evaluate_family`. `record_state`
carries a deferred refusal; a pre-1983 maximum sentinel is never payable.
402(q)(6) and RS 00615.010 bound worker and spouse reductions at FRA minus
744 months when the cohort is given in either beneficiary birth-year field.
RS 00615.692E bounds pre-1917 credits
at year-only maxima of 84 months through 1912, 72 for 1913, and 60 for
1914-1916 (the earlier bands depend on birth month);
legal credits remain refused because the bundle lacks their rate.

The own-benefit birth year must match the beneficiary's when both are
provided. When one is omitted, the other supplies the person's effective
cohort for validation and calculation. Every birth-year input denotes
SSA's January 2 through January 1
cohort; a January 1 birth uses the previous cohort year. RS 00615.301B.2
therefore fixes a widow's reduction period for every cohort, including
boundary cohorts. A supplied period must match it and reduction months
cannot exceed it. Under 403(a)(2)(D), retirement eligibility cannot be
later than birth year plus 62, but an earlier DIB eligibility year is kept.
These bounds and input-before-refusal order extend invariants 6 and 11.

The final denominator audit executed another minimized instance of
invariant 6: a closure constructing an own DIB with one prior-RIB reduction
month and duplicate child ids returned `dib_after_reduced_rib`. OwnBenefit
now carries that valid unsupported configuration without refusing in its
constructor; the refusal is raised by `own_monthly_benefit` or the family
coverage stage after every input check (402(q)(2)). The standalone primitive
also validates impossible reduction months before refusing. The new
own-input-order tests execute both construction styles and Hypothesis
duplicate, wrong-role and invalid reduction-field cases. Valid reduced-DIB
configurations retain the same refusal and denominator.

`household_month_outcome` validates every input and guard before advancing
any guard. It advances every record for the month and returns one household
outcome, attaching the record id to a record refusal. This extends
invariants 7-9 to the monthly assembly entry point. The guard does not
compute the saving-clause raise. A child leaving in June after a December
COLA can trigger refusal, and every later governed month remains refused,
including an aged-widow month in the next year. The review's executed
survivor case begins with a 2020 record, PIA $1,500 and maximum $2,584.20,
a mother and two children. A December 2025 COLA raises the total to
$2,648.70; one child leaves in June 2026 and the total falls to $2,306.20.
`test_review_child_departure_six_months_after_cola_refuses_later_widow`
executes the entire path, including a refused 2027 widow month.


## Dual entitlement and deduction before reduction

GN 02603.045 applies the new rule to benefits payable from October 1999
(the earlier First Circuit cases remain refused). GN 02603.050C defines
PTAP as the family maximum less the life-case PIA, auxiliary age reduction
amounts for deductees, and their partial payable amounts. Other deductions
are R2's. Its non-deductee formula is OB times PTAP divided by TOTOB less
the deductees' OBs, capped at OB and dime-floored. GN 02603.050A.2 excludes
a dual rate reduced to zero; all-dual families retain the ordinary maximum.
`maximum_redistribution_rates` accepts payable amounts and separate age or
other deduction amounts so R2 can extend deduction handling without
rewriting distribution. GN 02603.050D's temporary cases require R2 to
select each eligible household's denominator and supply its OB mapping
separately. This helper computes rates, not work deductions.

GN 02603.060 examples A.5, A.8, A.9 and B.2 are reproduced. A.5 pays
children $125 each and spouse $0 plus own $100. A.8 pays children $125 each
and spouse $0 plus reduced own $80. A.9 pays the aged spouse $112.50, one
child $150, and a dual child $0 plus own DIB $200. B.2 pays spouse $2.40
plus own RIB $64 and children $123.30 each: PTAP is $750 minus $500 minus
$0.90 minus $2.40, or $246.70. The own-RIB $16 age reduction is not removed
from this pool. Both C examples involve work deductions and belong to R2.

Invariants 1, 2, 5 and 8 extend to own RIB age reduction. The pure PTAP
helper is deterministic and independent of mapping order, returns only
non-deductee ids, caps rates at OB, floors to dimes, and allocates at most
the nonnegative pool. Separate supplied deductions reduce that pool
monotonically. Its independent exact formula property provides a
differential with zero tolerance. Own delayed credits and an actually
limiting RIB-LIM remain
`parisi_redistribution_ambiguous`: no captured example settles their
interaction with the PTAP age-reduction and partial-payable terms.


### Reading taken: zero reached after auxiliary age reduction

Source conflict `us:oasdi-dual-entitlement-zero-after-age-reduction`,
decided October 23, 2026 (the regulation's definition of the redistributed
amount, with the agency's worked accounting; P3). Ruling d1418 had kept it
refused. GN 02603.045 says the counted amount is "before any applicable
reduction for age". GN 02603.050C requires the "Age reduction amount for
all workers or deductees". GN 02603.050A.2 says "If dual entitlement
reduces a beneficiary's rate to $0.00 (technically entitled)" to disregard
that beneficiary. A method-B spouse with PIA $500, maximum $750, own RIB
$64 and 36 auxiliary reduction months has standard rate $83.30,
age-adjusted $62.40, and zero auxiliary payable.

Act 402(k)(3)(A) applies the own-benefit offset "after any reduction under
subsection (q)", so in a method-B case the $83.30 share divides into $20.90
withheld for age and $62.40 withheld for dual entitlement. 20 CFR
404.403(a)(5) excludes from the total "any amount not paid because of that
person's entitlement on another earnings record (see § 404.407)", and
404.407(a) measures that offset after the 202(q) reduction. GN 02603.060
B.2 states the same accounting ("In order to redistribute only the amount
being withheld because of dual entitlement we must account for the entire
$83.30 due B"), keeping the age slice in PTAP. So only the $62.40 is
redistributed: PTAP is $750 − $500 − $20.90 − $0 = $229.10, and each child
receives $114.50, a record total of $729. GN 02603.050A.2's disregard
applies, as in A.5, A.8 and A.9, when dual entitlement considered first
(.045's before-age measure; A.8: "we consider their dual entitlement
first") leaves nothing; here it leaves $83.30 − $64 = $19.30, so A.2 does
not apply.

The rejected readings stay pinned as diagnostics: disregarding the spouse
pays $125 each (it would also pass the $20.90 age reduction to the
children), and counting only .045's before-age amount ($19.30) pays $115.30
each, total $730.60 (it would treat $1.60 of the age reduction as withheld
for dual entitlement). Two blind adjudications on October 23 reached
$114.50; an intermediate draft of this pass had preferred $115.30 for its
continuity and was revised.
`test_method_b_zero_only_after_age_keeps_the_age_reduction_in_ptap` pins
the quotes and all three amounts; the Hypothesis property
`test_method_b_counts_payable_plus_age_reduction_until_a2` checks that a
method-B spouse counts its payable plus its own age reduction, that is
standard − min(own benefit, age-adjusted rate), until the own benefit
reaches the standard rate and A.2 disregards it, and that the children
never fall as the own benefit rises. The method-C property also executes a
positive excess that rounds to zero after age reduction, which counts the
whole excess under either reading.


## Disabled widow(er) benefits

402(e)(1)(B)(ii) and (f)(1)(B)(ii) provide disabled widow(er) entitlement
at 50-59. The caller attests medical eligibility and declares the worker's
insured status at death, which must be full insurance. RS 00615.310B.1
says "DWB are reduced by 28.5 percent. No additional reduction applies for
the period before age 60." B.3
recalculates earlier entitlements effective January 1984 without the pre-60
reduction. G therefore supports payment months from January 1984 and refuses
prior months as `disabled_widow_before_1984`.

DWB OBs use the widow basis. A disabled widow(er)'s OB shares the family
maximum and a disabled surviving divorced spouse's doesn't (next section).
Each rate then takes a 28.5 percent reduction whose amount rounds up to
a dime (402(q)(8); RS 00615.301). The RIB-LIM then applies under 402(e)(2)(D)
and RS 00615.320's general widow(er) rule.
RS 00615.315 discusses election between WIB and DWB, not sequencing of an
own RIB or DIB. Both own-benefit combinations remain refused as
`dual_entitlement_sequence`.

**Missing months.** The reduction period runs from 60, or from the first month
of entitlement if later, to full retirement age (402(q)(6)). Two rules can leave
fewer months than the 60 to 84 from 60 to full retirement age:

- **A first entitlement after 60.** A person can switch from the aged benefit to
  the disabled one between 60 and full retirement age, and "the reduction
  factors remain the same" (RS 00615.315A, .315B). The months before the first
  entitlement are missing at once.
- **Credited months.** Before the month the person attains 62, the reduction
  uses the whole reduction period (402(q)(1)(B)(i)). From that month it uses the
  adjusted reduction period if that is shorter (402(q)(1)(B)(ii)(I); 20 CFR
  404.412(b)). The adjusted period leaves out credited months from the start of
  the period through the month before 62 (RS 00615.580B.2). These are months
  with work deductions, months raised to the mother's or father's rate, months
  without entitlement after a terminating event and, before 2001, months in
  which a disabled widow(er) refused vocational rehabilitation (402(q)(7)(A),
  (D), (E); RS 00615.482B.3).

**Not settled: care that didn't raise the benefit.** 20 CFR 404.412(a)(4)
credits any month with a child in care. RS 00615.482B.3 credits only a month in
which the benefit was raised to the mother's or father's rate. R3 refuses such a
history (`docs/design/track_b_r3_arf_recompute.md`, "Refused pending Max:
nonbinding widow(er) child-in-care months"). It matters here too. Take the $1,000
family in the next section, with one of the two children in this person's care. A
mother or father would get $500, so this person gets $715 in each month at 60
and 61. At 62 the regulation leaves 60 of 84 months and pays $796.40. The manual
leaves all 84 and pays $715. G can't see this history, so the caller has to
settle it first. Declaring neither field takes the manual's reading, because it
states that no month was credited.

For an award before 60, RS 00615.590B determines the factor as if the person
attains 60 in the first month of entitlement. Months before 60 are outside the
reduction period (402(q)(6)), so the caller doesn't subtract them.

R3 refuses a disabled widow(er)'s adjustment (`arf_disabled_widow`), so the
caller certifies the months. `reduction_period_months` counts every month from
60 to full retirement age, and `reduction_months` counts those that remain:

| Declared | Reduction |
|---|---|
| Neither field, or zero months without a period | 28.5 percent. This states that entitlement began by 60 and, from 62, that no month at 60 or 61 was credited |
| Both, with at least one month | 28.5 percent x months / period, rounded up to a dime |
| A period with zero months, or without months | `InvalidFamilyInput`. Below full retirement age, the payment month itself is still in the period |
| Positive months without a period | `InvalidFamilyInput` |
| Months above the period, or a period that doesn't fit the birth cohort | `InvalidFamilyInput`, as for an aged widow(er) |
| More missing months than have passed since the birth cohort could first be 60 | `InvalidFamilyInput` |

The last row needs a birth year. SSA cohort Y attains 60 in January of Y+60 at
the earliest, so at most max(0, 12 x (y - Y - 60) + m - 1) months can be missing
in month m of year y. For cohort 1964 that is 0 in January 2024, 1 in February
2024 and 24 in January 2026.

Both examples have a $1,000 rate and a person born January 2, 1964, whose period
is 84 months:

- The person is first entitled to the aged benefit in January 2025, 12 months
  after attaining 60, and then switches to the disabled one. In December 2025, 72
  of 84 months remain. $285 x 72/84 = $244.285... rounds up to $244.30, and G
  pays $755.70, the same as for the aged role.
- The person is entitled by 60, and a child in care raises the benefit to the
  mother's or father's rate in all 24 months at 60 and 61. The person attains 62
  in January 2026 with 60 of 84 months left. $285 x 60/84 = $203.571... rounds up
  to $203.60, and G pays $796.40.

The caller answers for what the inputs don't show:

- G doesn't check that a disabled widow(er) is at least 50 or below full
  retirement age.
- G can't tell a later first entitlement from a credited month. Before the month
  the person attains 62, the caller leaves credited months in the count.
- From 62 to full retirement age, at most the 24 months at 60 and 61 can have
  been credited. G doesn't check that.
- The earnings test can need a disabled role after the survivors' full retirement
  age. From that month, `reduction_months` leaves out every credited month,
  those from 62 on included (402(q)(1)(B)(ii)(II); RS 00615.340). Declaring
  neither field then states that no month at all was credited. A person with no
  month left can't take the role (`docs/design/track_b_r2_ret_ledger.md`,
  "Reading taken: own-work age exemptions follow the declared type").
- G bounds the missing months by the earliest birthday in the cohort. Without a
  birth year, it doesn't bound them.

Captured DWB sources contain rules without monetary worked examples.
Invented hand references use a $1,000 OB: reduction $285 and payable $715.
A $1,000.10 OB has reduction $285.10 (up from $285.0285) and payable $715.
Invariants: with neither field declared, the reduction is exactly ceil-dime of
28.5 percent of the post-maximum rate, payments are nonnegative dime amounts,
are monotone in the rate, and equal the existing widow helper at a full
reduction period (zero-tolerance differential). With both, the reduction is
exactly ceil-dime of 28.5 percent of the rate times months over the period, and
a full period gives the same result as neither field. Family-maximum bounds and
beneficiary-order independence continue to hold. The DWB example and Hypothesis
tests execute these rules and the January 1984 boundary. The tests of the
missing months are in `test_track_b_gross_benefits_disabled_divorced.py`:
`test_credited_months_leave_the_reduction_from_62`,
`test_a_switch_from_the_aged_benefit_keeps_its_months`,
`test_a_period_needs_a_month`, Hypothesis
`test_the_adjusted_reduction_in_whole_dimes`,
`test_no_more_months_are_missing_than_have_passed_since_60`,
`test_the_bound_covers_only_the_disabled_roles`,
`test_the_months_and_the_period_must_fit`,
`test_one_field_alone`,
`test_the_limit_and_the_adjusted_reduction`,
`test_the_care_minimum_and_the_adjusted_reduction`,
`test_months_and_history_before_1978`,
`test_missing_months_can_date_the_entitlement_after_1977`,
`test_no_count_dates_an_entitlement_past_retirement_age`,
`test_deductions_keep_a_dated_entitlement`,
`test_ret_takes_the_adjusted_rate_from_g` and
`test_an_earlier_work_deduction_raises_a_later_dwb_rate`.

### Disabled surviving divorced spouse

[Issue 660](https://github.com/PolicyEngine/microcosm-dynamics/issues/660)
found that G had no role for a disabled ex-spouse aged 50 to 59 on a deceased
worker's record. `DISABLED_WIDOW` pays the right rate but puts the person
inside the family maximum. `DISABLED_SURVIVING_DIVORCED_SPOUSE` (W6/WR) keeps
the rate and leaves the person outside.

| Rule | Authority |
|---|---|
| A surviving divorced spouse of a fully insured worker can qualify at 50 with a disability | 402(e)(1), (f)(1); 20 CFR 404.336(c) |
| The benefit is 71.5 percent of the OB from January 1984, with no further reduction for months before age 60. A first entitlement after 60 or, from 62, credited months can raise it | RS 00615.310B.1, .301B.1.e, .315B; 402(q)(1)(B), (6), (7); 20 CFR 404.410(c)(2)(i), 404.412(b) |
| The maximum never reduces it, and everyone else is computed as if this person were not entitled | 403(a)(3)(C); 20 CFR 404.403(a)(3); RS 00615.680, .682 |

403(a)(3)(C) covers "a surviving divorced spouse under section 202(e) or (f)
for any month". It sets no age or disability test, and no captured source
dates it. G therefore applies it in every month it supports, as it does for
`SURVIVING_DIVORCED_SPOUSE`.

For a $1,000 PIA, a $1,500 maximum and two children, neither in this person's
care:

| Role beside the two children | Survivor benefit | Each child |
|---|---|---|
| `DISABLED_SURVIVING_DIVORCED_SPOUSE` | $715 | $750 |
| `DISABLED_WIDOW` | $429 | $450 |

RS 00615.682's worked figures are for an aged D6, so the registry lists both
new classes as invented-only. In every other respect G treats the two disabled
roles alike: the refusal of months before January 1984, the under-60 rule, the
missing reduction months, the insured-status rule, the RIB-LIM, the
child-in-care minimum, the refusal of an own RIB or DIB, and the input errors.
The child-in-care minimum still compares with a mother or father inside the
maximum. A deduction from this person's benefit frees nothing
for the family, because a readjustment counts only the people the maximum
covers (GN 02603.020B, note). One from the family's changes this person's
benefit only through the child-in-care minimum. That minimum reads the month's
deductions, because a mother or father whose share the maximum had cut can get
more when fewer people share it (402(q)(5)(D); RS 00615.340). In the family
above, put one child in this person's care and permanently deduct the other child's whole benefit. A
mother or father would then get $750, so this person rises from $715 to $750.
The child in care already gets $750, the original benefit, and stays there.
A temporary deduction does the same only for people in the deducted child's
household (GN 02603.050D.1).

| Invariant | Tests in `test_track_b_gross_benefits_disabled_divorced.py` |
|---|---|
| The issue's family pays $715, $750 and $750, and the maximum is the only difference from `DISABLED_WIDOW` | `test_issue_660_family_pays_the_manuals_amounts`; `test_the_same_family_with_each_survivor_role`; `test_only_the_maximum_separates_the_two_disabled_roles` |
| The ex-spouse changes no one else's row | `test_the_ex_spouse_alone_and_beside_a_disabled_widow`; Hypothesis `test_the_ex_spouse_changes_no_one_else` |
| Months, input errors and refusals match `DISABLED_WIDOW` | `test_months_before_january_1984_refuse`; `test_the_under_60_rule_at_each_boundary`; `test_the_months_and_the_period_must_fit`; `test_a_care_history_is_not_an_input`; `test_a_living_workers_record_is_an_input_error`; `test_the_worker_must_have_died_fully_insured`; `test_other_input_errors_precede_the_1984_refusal`; `test_an_own_benefit_refuses` |
| Care, RIB-LIM and delayed-credit history | `test_a_child_in_care_raises_the_rate_to_a_mothers`; `test_the_deceaseds_reduced_benefit_limits_the_rate`; `test_delayed_credits_need_no_may_1978_history_outside_the_maximum` |
| With no child in care, deductions move money only inside the maximum | `test_a_deduction_moves_money_only_inside_the_maximum` |
| A child's deduction can raise the child-in-care minimum | `test_a_childs_deduction_can_raise_the_care_minimum`; `test_ret_a_childs_excess_can_raise_the_care_minimum` |

`GROSS_BENEFITS_VERSION` became `track-b-g-v3` here. The version moves when G begins
to compute a configuration that it used to refuse or couldn't express.


## Social Security Fairness Act

Pub. L. 118-273 was enacted January 5, 2025. The captured GN 02608.100
and RS 00605.360 bodies state that it eliminates GPO and WEP "for benefits
payable for months after December 2023" and that regular payments begin
with benefits due for January 2024, paid in February 2024. This is the
benefit-month boundary, not the enactment month or check month. A declared
GPO condition remains `government_pension_offset` through December 2023;
from January 2024 it has no effect on G's computed benefit.

G takes a PIA; it does not compute WEP. Before January 2024 the caller is
responsible for the WEP-affected PIA and associated maximum (RS
00605.360C.3). From January 2024 supply the regular-formula eligibility-year
PIA and its COLAs to rebuild the regular maximum. Keeping a pre-repeal
WEP PIA as input would not implement the repeal. The captures have 2025
transmittals despite older displayed page dates; the pinned body supplies
the repeal text. Invariants: exact equality between flagged and unflagged
post-repeal families and households; refusal retention before repeal; and
input validation preceding either payment-month branch. SSFA example and
Hypothesis tests execute the December 2023 / January 2024 boundary.

## Independently entitled divorced spouses and parents

From January 1985, `WORKER_NOT_ENTITLED` identifies a living, insured,
eligible worker who has not claimed. The caller attests two continuous
years of divorce for each beneficiary (202(b)(4)(A), (c)(4)(A); RS
00202.005 and .100). Only divorced spouses are admitted on this retirement
record. Their OB is half the eligibility-year PIA after applicable COLAs,
with the ordinary spouse age reduction and dual-entitlement methods. They
are outside the maximum, and no worker payment is added. The public
`WorkerRecord` and `RecordState` accept this form; household checks distinguish
an unclaimed living worker from a deceased worker. A WEP-affected worker
record, declared with `WINDFALL_ELIMINATION_PROVISION`, is refused for IEDS
before January 2024 (RS 00202.100's WEP note). That flag has no effect from
January 2024 under Pub. L. 118-273. Ordinary records still take the caller's
correct PIA; this layer does not calculate WEP.

Parents on survivor records use 82.5 percent for one entitled parent and
75 percent each for two, floored to a dime (202(h)(2); RS 00209.015). The
maximum applies before 202(k)(3)(A)'s own-benefit offset. There is no age
reduction. A parent's own RIB must be less than 82½ percent of the PIA, or
75 percent when another parent is entitled, to establish entitlement
(402(h)(1)(D); RS 00209.001 states the test with the OB). This compares the
actual reduced or credited own RIB with the unrounded statutory share,
rather than the dime-rounded OB or the own PIA. An own-DIB parent
remains technically entitled even if no parent benefit is payable (RS
00209.015); that parent still counts for the two-parent rate. More than two
declared parents is refused as `parent_benefit`: the captured one/two-parent
rules do not settle that configuration.

Reading taken (October 23, 2026), source conflict
`us:oasdi-parent-entitlement-count-interval` (P1, the Act's operative
words). Ruling d1418 had kept it refused. RS 00209.001 requires "not be
entitled to retirement insurance benefit (RIB) equal to or exceeding
the amount of the parent's original benefit (One parent = 82 1/2%; Two parents
= 75%);". RS 00209.015 distinguishes "2. One parent entitled" from
"3. Two parents entitled". For PIA $1,000 and maximum $1,750, two potential
parents, one with own RIB $780, qualify together at the one-parent OB of
$825 but that first parent's RIB exceeds the two-parent OB of $750. Counting
two first excludes that parent and pays the other $825; testing eligibility
at $825 first would count two and pay the other $750 (a $75 difference),
while paying no auxiliary to the $780 own-RIB parent.

The Act decides it. 402(h)(1)(D) tests the own RIB against 82½ percent "if
the amount of the parent's insurance benefit for such month is determinable
under paragraph (2)(A) (or 75 percent of such primary insurance amount in
any other case)", and (h)(2)(B) applies 75 percent "For any month for which
more than one parent is entitled". The entitled set must satisfy that test
for every parent at once. The parent without an own RIB is entitled
whatever the other does, so the $780 parent's benefit, if entitled, would
be the two-parent rate, which $780 reaches: that parent is not entitled,
and the other parent alone is paid $825 under (h)(2)(A). The other one-pass
order ends with one parent paid at the two-parent rate, which (h)(2)(A)
contradicts. With two parents whose own RIBs both lie in the band, either
parent alone satisfies the test for both, so `parent_benefit` still
refuses that configuration by name (filing order, which the inputs omit,
might settle it). The thresholds are the unrounded 82½ and 75 percent of
the PIA that (h)(1)(D) names, not the dime-floored OBs RS 00209.001 speaks
of (P1): at PIA $1,000.10 a lone parent with own RIB $825.00 is entitled
(below $825.0825), with $0 payable.

`test_parent_entitlement_count_counterfactual_changes_payment_by_75`
executes both one-pass orders with a test-only exact helper and asserts
that the public result is the consistent one: the $780 parent not
entitled, the other parent paid $825. The Hypothesis test
`test_parent_count_counterfactual_orders_cycle_across_the_refused_band`
keeps the two one-pass orders' count reversal as a diagnostic.
`test_one_parent_in_the_band_yields_to_the_other_parent` checks the reading
across the whole band; `test_two_parents_in_the_band_refuse_because_either_alone_qualifies`
the remaining refusal; and
`test_parent_entitlement_satisfies_402h1d_for_every_parent` is an exact
differential against a brute-force enumeration of every entitled set that
satisfies 402(h)(1)(D) for both parents, with no own benefit, an own DIB or
an own RIB anywhere: G computes exactly the unique consistent set and
refuses exactly when there is more than one.

Invented hand references (the captures publish rules without monetary
worked examples for these classes): PIA $1,000 pays a solo parent $825 or
two parents $750 each. An own RIB of $1,000 reduced for 36 months is $800
and leaves a solo-parent auxiliary of $25. Two parents and a child with
maximum $1,500 and one parent's own DIB $600 pay $0/$750/$750; own DIB $100
pays $400/$550/$550 after redistribution. IEDS OB $500 reduces to $375
for 36 months. With method C, own PIA $200 reduced to $160 leaves the
$300 spouse excess reduced to $225; the own record is counted once when
present in the household.

Additional executed invariants are: parent rates follow the entitled count;
own DIB remains technical while disqualifying own RIB does not count;
parent allocations retain exact dime arithmetic, maximum bounds and order
independence; adding a subject child cannot increase an existing payment;
IEDS has no worker payment, ignores the maximum, and adding another divorced
spouse leaves existing payments unchanged; dual offsets remain nonnegative
and exact; January 1985 and January 2024 boundaries are deterministic;
refusals remain in denominators and every invalid family is checked first.
The new parent/IEDS tests execute examples and Hypothesis checks beside them.

## Registry, coverage and invented denominators

`tests/data/track_b/gross_benefit_examples.yaml` is the single statutory
worked-example registry. Its 29 entries reproduce 216 figures quoted from
the manifest's captures and 65 separately labelled derived rates or
whole-dollar floors. Each figure links an output path, exact expected value
and verbatim capture literal. The .910 erratum retains published $899.52
beside the formula's $889.52. Bulletin presentation rounding is separate:
Table 1's displayed $659 is an exact $658.50 rate and a statutory $658
whole-dollar payment, with whole-dollar family total $1,974. These derived
figures are not represented as printed source figures.

The tag vocabulary enumerates record kind, every role, reductions, credits,
dual method, binding/disability maxima, redistribution, outside-maximum
roles, RIB-LIM, COLA, DWB, parent, IEDS, SSFA and widow child-in-care
classes. All 48 supported classes have a registered example or one of 18
explicit invented-only explanations with test references. The coverage
test derives kind and role classes from G's enums; a missing supported
class, figure or source literal fails. Hypothesis tests execute
completeness, class loss, determinism and scenario order independence.

`scripts/track_b_g_conformance_report.py` writes the canonical JSON report
under this design directory. The exhaustive declared product is three
record kinds, all 66 role multisets of sizes zero through two, eight dual
modes, two reduction flags, three payment eras, fifteen single-condition
choices and three current child-in-care inputs (`None`, `False` and the first
entitled child's id). Focal flags apply to the first beneficiary in Role
enum order; empty multisets with a beneficiary flag are invalid. Fixed
invented money, cohort and snapshot assumptions are stated in the artifact.
Conditions are none or one declared record/beneficiary flag; combinations
beyond that finite axis and larger families are not claimed as enumerated.
The care input
applies to every widow(er) and divorced-spouse role in the cell; divorced
spouses explicitly attest False for first-entitlement care. A named-child cell without a
child is invalid, and unknown care with an entitled child refuses. Cells
without these roles still retain all three care choices in the denominator.
The lattice declares no reduction period for a disabled role, so a cell that
gives one 36 reduction months is invalid. The tests cover declared periods.

There are 427,680 cells: 9,545 supported, 67,117 refused and 351,018 invalid.
All cells stay in the denominator. Forty named invented witnesses form
a separate denominator, one executed refusal for every retained reason,
including historical, multi-record and protected-path cases absent from the
lattice. The `own_rib_history_before_1978` witness retains the cohort-1912,
own-PIA-$1,000, RF1 case; that reason is absent from the lattice's fixed
1946 cohort. The `reduced_benefit_history_before_1978` witness adds the
cohort-1912 spouse with no own benefit and RF1; its lattice count is also
zero. Statutory registry counts are separate again. These are invented
configuration counts, with no population weights or population claim.

Report invariants are unique/exhaustive declared cells, supported/refused/
invalid conservation, reason and era conservation, deterministic/order
independent classification, invalid-before-refusal order, separate
denominators and canonical byte equality on regeneration. Each is executed
by example and Hypothesis checks in the conformance-report tests. The
original review's ten deliberate mutations failed and were restored; the
commands and failing tests are listed in the pull request (#530). Fix-round
mutation evidence is recorded separately in `scratch/review`.


## Fix round of October 12, 2026

RS 00615.320A.3 applies RIB-LIM only when the widow's rate after maximum
and age reduction exceeds both 82.5 percent of the death PIA and the RIB
or DIB the deceased would receive. A declared limit that cannot change
this rate does not trigger the Parisi refusal. The review's invented
PIA $1,000, maximum $1,750, old RIB $100, widow own RIB $200 case has
standard widow $700 below the $825 threshold; redistribution pays widow
$500 and children $625 each, exactly as without the irrelevant limit.
Equality and a case where age reduction makes the limit irrelevant are
separately pinned. Actually limiting redistribution remains refused.
The direct historical-DIB guard now follows the same coverage rule as the
builder (RS 00615.740B.2). RS 00202.100 requires the WEP PIA for pre-2024
IEDS; G's comment now describes that calculation as unimplemented.

### Widow DRC saving clause

RS 00615.712 protects beneficiaries entitled for May 1978 against a future
reduction because a widow(er) receives the deceased's delayed credits.
The capture says, "The only criterion for this to apply is entitlement for
the specific month of 5/78." Entitlement in another month does not establish
or exclude protection. Benefit-rate preservation is not implemented;
`WIDOW_DRC_SAVINGS_CLAUSE` marks a protected beneficiary and refuses the
family as `widow_drc_savings_clause`. A direct `RecordState` can declare
that protection with `widow_drc_savings_clause=True`.

When a widow(er) subject to the maximum has an OB that may include
deceased-worker delayed credits and another beneficiary is subject to the
maximum, both direct and built snapshots need
`widow_drc_savings_clause=False` or complete first-ever DIB history that
excludes May 1978 protection. The default `None` refuses as
`widow_drc_savings_clause_history_unknown`. `first_dib_entitlement=None`
means unknown history; it does not attest no DIB. Modern current
eligibility does not exclude May 1978 protection: RS 00615.736B.2b permits
a new eligibility year after an earlier DIB period ended. A known
first-ever DIB entitlement after May 1978 excludes the protection; one on
or before that month does not. The larger-OB input also represents
windexing without a separate cause field, so an explicit exclusion is
needed to distinguish that case when the history cannot settle it. Existing
published snapshots attest exclusions from their captured facts: no DRC
widow, windexing, or first survivor entitlement in March 2000. Invented
snapshots explicitly assume no protected May 1978 beneficiary. All family
input checks precede either new refusal.

The published .712 case has March 2000 entitlement, PIA $400, ordinary
maximum $700, a child continuously entitled since March 1978, and widow
DRCs $10. Widow OB $410 plus child OB $300 totals $710. Ordinary
apportionment gives widow $404.20 and child $295.70. Protection keeps the
child at $300, so the master record's savings maximum is $704.20 and the
whole-dollar total is $704. The test independently reproduces every step
and checks every figure against the capture. G refuses the family with
either $700 or the master-record $704.20 maximum. The prior code paid
$406.60/$297.50 using that latter maximum (whole-dollar total $703).
This is an omitted settled rule, not a competing statutory reading.

### Widow(er) with an entitled child in care

RS 00615.340 states, "Any month a person receiving a reduced widow(er)
benefit has an entitled child-in-care they cannot receive less than the
amount a mother and father would receive. The benefit amount is raised
for all months the child is in care." RS 00615.010 repeats that minimum.
The policy applies to benefits payable from January 1973. G's pre-1983
payment scope already refuses every earlier month; it does not extend the
floor to historical months outside that scope.

`child_in_care` names one entitled child on the same worker record for the
payment month. `False` explicitly attests no entitled child in care;
`None` is unknown. Invalid ids, another record's child, non-child ids and
non-entitled children are input errors before any coverage refusal. When
an entitled widow(er) and an entitled child are present but care is unknown,
`widow_child_in_care_unknown` refuses and preserves the invented row and
its weight. The generic reduced-WIB rule covers disabled widow(er)s too.
RS 00615.340 expressly includes a surviving divorced spouse who elected
reduced benefits. The hypothetical mother/father benefit under 202(g)
remains subject to the maximum: 403(a)(3)(C) exempts divorced-spouse
benefits under 202(b)/(c) and surviving-divorced-spouse benefits under
202(e)/(f), and does not name 202(g). The actual surviving-divorced payment
stays outside the maximum and does not lower anyone else's share.

The comparison replaces the caregiver with a mother/father entitlement,
whose OB is 75 percent of the death PIA (202(g)(2)), applies the family
maximum and settled Parisi rules as that entitlement would be paid, and
keeps any own-benefit offset. Every other member keeps its declared facts,
another caregiver's care included. The widow gets whichever amount is larger.
With PIA $1,000 and maximum $1,750, a 1935 widow reduced for 60 months and
one child receives $750 with the child in care, rather than $715 without;
the child receives $750 in either case and the caring total is $1,500.
With two children and a binding maximum, the mother/father share is
$583.30, rather than the unadjusted $750 OB; the ordinary widow rate is
$500.50 and each child keeps its ordinary widow-family $525 share. The
caring total is $1,633.30. This pins reduction after the maximum without
reallocating the children's ordinary widow shares.

For a surviving divorced spouse and two children with the same $1,000 PIA
and $1,750 maximum, the hypothetical mother receives $583.30. The ordinary
divorced widow receives $715, so current care leaves that payment at $715;
each child receives $750, total $2,215. RS 00615.682 supplies a published
control through this same path: PIA $203.90, maximum $305.90, hypothetical
mother $101.90, actual divorced widow $145.70 after 60 reduction months,
and children $152.90 each. The record total is $451.50, and individual
215(g) floors sum to $449. Every published figure is checked verbatim in
the manifest-listed capture. The minimized invented dime case has PIA
$0.40 and maximum $0.60: the widow receives $0.20 rather than $0.30.
The minimized whole-dollar case has PIA $2.70 and maximum $4.00: the widow
receives $1.90, floored to $1, rather than $2.00, floored to $2.

Example a in RS 00615.340 publishes 64 reduction months and 71.5 percent
WIB, raised to 75 percent for January-June 2005 while an entitled child
is in care, then returned to 71.5 percent in July. Example b publishes
16 reduction months and about 92.9 percent, unchanged because it exceeds
75 percent. The registry's invented $1,000 PIA gives exact rates $715.00,
$750.00 and $928.70, and floors each monthly payment under 215(g). The
source's "about 92.9%" is presentation rounding of 92.87 percent after
the dime reduction; both values are retained separately, without an
erratum or adjusted statutory calculation.

RS 00615.340 states, "At FRA attainment the widow(er) is granted an ARF
to remove all months the increase was applied". G computes the current
floor only. R3's certified mother/father-rate months already cover these
ARF crediting months; G does not reduce the supplied reduction-month count
or perform the FRA adjustment. A higher WIB is unchanged and earns no ARF
credit from this rule. The odd-period, care-minimum and unknown-prior-DIB
findings correct omitted settled rules and inputs. They introduce no new
competing statutory reading; the prior Needs Max's judgment items remain.

### Artifact compatibility and registry truth

The committed depletion-cut illustration retains its original provenance
commit and recorded `track-b-g-v1` version. The unit compatibility test
reconstructs each G-using household's worker, spouse and COLA inputs for
every recorded month and requires exact equality of PIA, maximum, binding
flag, worker payment, spouse OB, spouse payable and spouse payment. It
uses the published-NAWI unit bundle. The provenance gate executes this
proof before excluding exactly `gross_benefits.py` from its source pin.
No artifact bytes or recorded provenance are changed.

The `ssb-table-a1` registry tag is `maximum:binding`: its $1,800 maximum
leaves $300 for each child after the $1,200 worker. Every example's maximum
tag is now checked against its computed scenarios. The conformance JSON
is regenerated with this tag and the named .712 refusals, including the
expanded condition axis and both new refusal witnesses. These remain
invented configuration counts without population weights or claims.

### Non-finite parameter bundles

The 402(q), 402(b)-(f) and 402(e)(2)(D) bundle cross-check rejects NaN and
both infinities with the same `InvalidFamilyInput` (also a `ValueError`) as a finite statutory-rate
mismatch. The eight checked values are both worker monthly reduction rates,
both spouse monthly reduction rates, the survivor reduction floor, the
RIB-LIM PIA share, the spouse PIA share and the survivor PIA share. The
existing absolute tolerance remains `1e-7`; accepted decimal encodings are
still replaced by the exact statutory fractions (RS 00615.005B).

The reviewed-head comparison admitted NaN because its absolute difference
never exceeded the tolerance. Household paths could also refuse combined
records before checking any rate, even a finite mismatch. Each record's
input-validation pass now checks the bundle before household coverage
decisions, including `household_month_outcome`, so invalid parameters cannot
become coverage outcomes or advance a monthly guard. `evaluate_family`
continues to catch coverage refusals only.

The numeric audit found another minimized counterexample: an infinite FRA,
PIA $1,000, cohort 1960, zero reduction months and zero delayed-credit months
returned $1,000; the credit-window helper returned non-finite windows for
all three non-finite values. All three FRA lookups now share a finite check
before computing the 416(l) reduction bound or the 402(w)(2)(A) credit
window. NAWI and annual delayed-credit rates already reject non-finite
values through exact conversion; the two 36-month bracket checks already
reject them by equality. G does not consume the bundle's PIA factors, wage
base, four-year delayed-credit cap or default survivor reduction period.

Executed invariants in
`tests/test_track_b_gross_benefits_fix_round_3_rates.py` are:

- Every non-finite checked rate raises an input error before coverage
  refusal at the single-family, household and evaluated entry points;
  guarded household input errors leave every guard at its current month.
  The full example matrix and Hypothesis
  `test_nonfinite_rate_never_becomes_a_coverage_outcome` execute this.
- Finite rate encodings inside the existing tolerance produce exactly the
  same `StatutoryRates` fractions and provenance as the ordinary bundle.
  Hypothesis
  `test_finite_rate_tolerance_preserves_exact_statutory_fractions`
  executes this identity across all eight values.
- A non-finite FRA cannot produce a benefit or credit window.
  `test_nonfinite_full_retirement_age_is_an_input_error` and Hypothesis
  `test_nonfinite_full_retirement_age_never_produces_a_credit_window`
  execute the rejected values and cohort ranges.

Healthy-bundle controls retain the `non_aime_formula_pia` and
`combined_family_maximum` refusals and their denominators. No supported
monetary rule, rounding order or source-conflict default changes. The three
decision sites link the Axiom source-conflict ids in comments; the parent
counterfactual above now executes the $75 difference using a test-only
helper. No new source capture or published monetary example is introduced.

### Divorced spouse with an entitled child in care

RS 00615.010 exempts both spouses and divorced spouses from age reduction
in months with an entitled child in care. RS 00615.201A.2 states that with
RIB entitlement the spouse payment for such months is always the
unreduced spouse benefit less the reduced RIB. This implements the care
exemption in 202(q)(5); the available primary excerpt captures
402(q)(5)(A)(ii), while the direct 402(q)(5)(B) body remains an existing
source-inventory limitation. No additional direct-primary-source coverage
is claimed. A current-care divorced spouse retains its 403(a)(3)(C)
outside-maximum role, and its payment does not depend on ordinary method
B/C chronology or on auxiliary reduction months. The existing own-PIA
entitlement threshold and unsupported DIB sequencing are unchanged.

`child_in_care` now accepts a named entitled same-record child for a
`DIVORCED_SPOUSE`. `False` attests no current care, and `None` is unknown;
an entitled child on the record then requires an explicit attestation.
`first_entitlement_child_in_care` is a divorced-spouse-only Boolean or
unknown. RS 00615.201A.2 exempts all pre-FRA months if the child was in care
in the first month of divorced entitlement, and RS 00615.010 says that
exemption continues after the child's benefit terminates. Current care
settles the amount without that history. Without current care, an explicit
False initial-care attestation permits the ordinary aged formula. Unknown
or True initial-care history refuses as `divorced_spouse_care_history` if
the ordinary and exempt auxiliary payables differ. Conversion, FRA and ARF
history after care ends are outside this monthly snapshot. If the settled
payables are identical, missing history cannot change money and the month
remains supported. Different unused intermediate rates are disclosed in
the beneficiary note, with `age_adjusted_rate` showing the ordinary
diagnostic rate. Existing invented aged fixtures now explicitly attest no care
in either month; their expected amounts have not changed.

The reviewer's invented PIA $1,000, maximum $1,500 and own PIA $200 with
36 own reduction months give own RIB $160. The unreduced outside-maximum
spouse OB is $500, so the auxiliary payment is $340. The worker receives
$1,000 and the child $500, giving record total $1,840. This holds for both
direct `RecordState` and built `record_state`, auxiliary RF zero or 36,
and either entitlement order. Without current or initial care, ordinary
method C still pays $300 at RF zero and $225 at RF 36. The minimized
invented case has PIA $0.30, maximum $0.40, own PIA $0.10 and one own
reduction month: own RIB rounds to zero and the care auxiliary pays $0.10,
rather than the previous zero.

The new current-care formula is differentially checked against the
ordinary `SPOUSE_CHILD_IN_CARE` surface on a nonbinding maximum, and the
direct and built record paths are compared exactly. There is zero
rounding tolerance. The source-settled fixes do not reopen or change the
PR's existing needs-Max items, including rulings d1418 and d1338.

## Fix round 5 of October 14, 2026

The review's two findings are source-settled corrections. The existing
Needs Max's judgment items and rulings d1418 and d1338 remain unchanged.
No new capture, source erratum or published worked example is introduced.
Verification remains statutory conformance on invented cases only.

### Effective beneficiary cohort

RS 00615.003A.1 says, "People Born 1/1/38 or Earlier FRA for retirement
or spouse's benefits is age 65." RS 00615.010 states that RIB is reduced
by months of entitlement before FRA. With 402(q)(6)'s age-62 floor, the
1935 cohort therefore admits at most 36 own-RIB and spouse reduction
months. G previously lost that known cohort if the other duplicate
birth-year field was omitted. It could support RF37 or count the invalid
input as a GPO refusal with invented weight 7/3.

The validation pass now resolves one cohort and passes immutable copies
with that year to all own and auxiliary checks and computations. It also
preserves RS 00615.301B.2 widow periods and the pre-1929 method-D refusal.
The standalone `OwnBenefit` constructor still requires its own birth year
when delayed credits are positive; a later beneficiary cannot supply
metadata before that constructor runs. The new placement differential
covers validly constructed own benefits with zero delayed-credit months.

The reviewer case has survivor PIA $1,000, maximum $1,750 and own PIA $100.
RF37 now raises `InvalidFamilyInput` before GPO or payment; RF36 pays own
  RIB $80 and widow auxiliary $920 when GPO is absent. Both omission
directions, both equal fields and all five entry points are tested on
direct and built snapshots. The minimized positive-dime case, PIA and
own PIA $0.10 with RF37, is also invalid. RF36 with GPO through December
2023 retains the valid `government_pension_offset` refusal and weight 7/3.

The broader invariant generator formerly admitted the same invalid pairs:
a 1929 widow with own RF37 and an omitted own birth year, and a spouse
with auxiliary RF37 whose own delayed credits supply cohort 1929.
Hypothesis minimized and executed both. Its valid-family strategy now
draws own and auxiliary months within the effective cohort's legal bound;
the global own RF1-60 and auxiliary RF0-60 ranges remain reachable.
Every existing invariant assertion, published figure and invalid-input
test is retained. Invalid rows are not caught or filtered as refusals.

### Settled care-history payment

202(k)(3)(A) says the benefit "shall be reduced, but not below zero" by
the own benefit. The review's retirement PIA $1.10, maximum $1.60,
divorced-spouse own PIA $0.50, own RF36 and DRC48 produce own RIB $0.50
and spouse OB $0.50. Ordinary method C gives intermediate $0.40; the
care-exempt intermediate is $0.50 (RS 00615.201A.2). Both histories pay
zero after the own-RIB offset, so missing or protected initial-care
history now supports that settled payment. The own and auxiliary
whole-dollar amounts are both zero; the record pays only the worker's
$1.10, floored to $1.

The `age_adjusted_rate` field retains the ordinary $0.40 as a diagnostic;
the note explicitly records both intermediate alternatives. This
beneficiary is outside the maximum under 403(a)(3)(C), so the diagnostic
is excluded from both the subject total and `savings_clause_total`.
It cannot change another beneficiary's rate or a 403(a)(5) guard total.
The minimized auxiliary-RF witness is PIA $0.30, own PIA/RIB $0.10 and
one spouse reduction month: ordinary intermediate zero and exempt
intermediate $0.10 both pay zero. Both examples and the Hypothesis
payment differential pin the boundary; cases whose payables differ still
refuse as `divorced_spouse_care_history`, retain their weights and block
totals. The earlier $715 surviving-divorced caregiver and $340 current-care
divorced-spouse regressions remain exact.

## Fix round 6 of October 14, 2026

Verification class: statutory conformance on invented cases only. This
round introduces no population, behavioral or forecast claim, source,
published example, statutory interpretation or refusal code. The earlier
Needs Max's judgment items and rulings d1418 and d1338 remain unchanged.

### Cohorts across household records

The round-5 reviewer traced, but did not execute, a cross-record omission.
It reproduces at f4799e04: worker p on record A has PIA $100 and cohort
1935; worker q on B has PIA $1,000 and maximum $1,500. Person p is also
q's spouse with RF37 and declared own PIA $100, but no duplicate cohort.
December 2023 incorrectly pays p an auxiliary $298.30 ($298 whole dollars),
or counts a GPO refusal with weight 7/3. Supplying conflicting cohort 1960
on that declared own benefit produces the same incorrect result. Both
guards incorrectly advance to January 2024.

RS 00615.003A.1 fixes the 1935 person's FRA at 65, and 402(q)(6)'s age-62
floor permits only 36 spouse reduction months. The household now resolves
one cohort from all supplied worker, beneficiary and own-benefit years,
rejects conflicts even without delayed credits, and uses immutable copies
in both household entry points. Resolution works in either direction:
a beneficiary's known cohort also bounds their own worker record. All
family inputs are checked before any coverage refusal or guard advancement.

| Invented configuration | Result |
| --- | --- |
| Worker cohort 1935, spouse RF36, duplicate cohort omitted or equal | Supported: auxiliary $300; household $1,400, also $1,400 whole dollars |
| Same RF36 case, pre-2024 GPO flag | `government_pension_offset`; row and weight 7/3 retained |
| Worker cohort 1935, spouse RF37 | `InvalidFamilyInput`; neither guard advances |
| Worker cohort 1935, beneficiary or declared own cohort 1960, RF36 or RF37 | `InvalidFamilyInput` before GPO; neither guard advances |

The failing-first regressions cover both direct and built snapshots and
both household entry points. A positive-dime minimization, own PIA $0.10
and RF37, still raises. Hypothesis exercises all seven nonempty metadata
placements, own and auxiliary reduction bounds, reversed record order,
unchanged inputs, conflict priority, refusal weights and guard state.
The RF36 payment differential equals the standalone family computations
exactly; no rounding tolerance is admitted.

### Preserved care diagnostics

The equal-payable care-history diagnostic now appends to `row.note`, with
a separator only when an earlier note exists. No payment rule changes
(202(k)(3)(A); RS 00615.201A.2). The current entitlement function emits
nonempty notes only for unentitled rows, so this was a latent overwrite;
there is no current public-input example with an earlier entitled-row note.
The regression explicitly injects that note at the entitlement boundary
while retaining the real computation, using the earlier PIA $0.30 / own
RIB $0.10 / spouse RF1 case. Both intermediate histories pay zero.
Hypothesis proves the earlier text survives and every other benefit field
equals the unmodified diagnostic case, including the empty-note case.

These fixes extend invariants 6-8, 19 and 20. The retained source/hash,
registry, round-3/4/5, conformance-report and depletion-cut compatibility
checks continue to apply. Cohort resolution does not implement combined
family maximums or multiple auxiliary entitlement; both remain refused.

## Fix round 7 of October 15, 2026

Verification class: statutory conformance on invented cases only. This
round preserves all earlier controls and introduces no population,
behavioral or forecast claim. The earlier Needs Max's judgment items and
rulings d1418 and d1338 remain unchanged.

Worker cohorts now survive record construction independently of own-benefit
entitlement and record kind. The unclaimed 1935 worker's RF37 spouse row
raises `InvalidFamilyInput` in both household APIs, before GPO or any guard
advancement (402(q)(6); RS 00615.003/.010). RF36 pays $375 auxiliary and
$1,375 household total, or retains the valid GPO refusal and weight 7/3.
Direct and built records, cohort placements and record order agree exactly.

Positive own-RIB reductions for known cohorts before 1916 now refuse as
`own_rib_history_before_1978`, because RS 00615.005C.2 requires historical
PIA and money-reduction inputs that G does not carry. The review's 1912,
$1,000, RF1 case no longer reports the unsupported $994.40 result.
Its refusal stays in the separate 27-witness denominator; the fixed-cohort
356,400-cell lattice remains unchanged. Invariant 21 records the historical
scope, input-error priority and supported zero/no-reduction boundaries.

The own-RIB widow boundary remains conservatively at cohort 1929. The
design, module documentation and refusal diagnostic now distinguish that
implementation limit from the source's January 2, 1928 boundary
(RS 00615.010/.020B). The known 1928 over-refusal and the 1929 control,
$200 own plus $800 auxiliary, are explicit; no alternative statutory
interpretation was selected.


## Fix round 8 of October 15, 2026

Verification class: statutory conformance on invented cases only. No
population, behavioral or forecast claim, real data, new source capture or
published monetary example is introduced. The earlier $715 surviving-divorced
caregiver, $340 divorced-spouse caregiver, per-person and household cohort
controls remain required. Rulings d1418 and d1338 are unchanged.

### Identical validation at every entry point

Section 203(a)(2)(A), with the earlier-DIB exception in 203(a)(2)(D),
requires retirement eligibility no later than the insured person's age-62
year. The shared check now uses the resolved `worker_birth_year`, whether
or not the worker is entitled. Both `record_state` and the input-validation
pass used by family, household and guarded calculations call it.

The review's unclaimed cohort-1935 worker, eligibility year 1998, PIA
$1,000 and maximum $1,500, with a divorced spouse flagged for GPO in
December 2023, now raises `InvalidFamilyInput`. No weight is counted and
no guard advances. The same error occurs when both monetary fields are
zero. Eligibility year 1997 remains a valid GPO refusal with weight 7/3.

The differential also minimized an order disagreement to two zero-PIA
records: record-0 declared a non-AIME PIA and record-1 had a spouse with
GPO. The ordinary household path followed insertion order while the
monthly-outcome path sorted record ids. Both now compute in sorted record
order after validating every input, selecting the same refusal without
changing any payment rule. An invalid later record still raises before
an earlier record's coverage refusal.

Invariant 20 now includes eligibility/cohort consistency independently of
entitlement, exact canonical payment and refusal equality across the
builder, direct snapshot, household and monthly-outcome routes, preserved
inputs, and unchanged guards after errors. The new entry-point Hypothesis
tests generate unclaimed and deceased workers, missing and conflicting
cohorts, dual entitlement, GPO and multiple records. Multi-record comparisons
use the household APIs because standalone family computation cannot assert
cross-record consistency. Refusal equality uses the reason code; input
errors use the exception class. Supported comparisons use exact fractions
and whole-dollar amounts, with zero tolerance.

### Historical reductions for auxiliaries and survivors

RS 00615.005C.2 states that its money-history method applies in "all cases
involving single entitlement to actuarially reduced benefits prior to 1/78".
The required current money amount of reduction and current unreduced rate
are not supplied by this snapshot. A modern reduction factor alone cannot
recover their ratio. RS 00615.201 and .301 also distinguish historical
rounding: before June 1982, spouse benefits rounded upward and widow
reductions rounded downward. A modern rate of zero after rounding is
therefore not proof of a historically settled zero.

Reduced spouse and divorced-spouse entitlement can begin at age 62, so
cohorts before 1916 can predate January 1978. Aged widow entitlement starts
at 60, but RS 00615.310A states that DWB converts to reduced aged widow
benefits at FRA. DWB starts at 50; an aged widow or surviving divorced
spouse born before 1928 can therefore carry a pre-1978 disability history.
The inputs do not exclude that route. These auxiliary cases refuse as
`reduced_benefit_history_before_1978` when the relevant amount is unsettled.
Own RIB retains `own_rib_history_before_1978` and its age-62 boundary.

The coverage check conservatively propagates the full zero-to-unreduced-rate
interval for the missing historical reduction through the applicable own
benefit offset, RIB-LIM and child-care minimum. These are safe bounds, not
a claim that every endpoint is attainable for every dated award. It does
not invent historical money inputs. It dates an award from its current RF only
for a disabled role whose missing months prove a first entitlement after 1977
("Reading taken: DWB after January 1984").
Zero reduction, no payable rate, current spouse care, a zero method-C
excess, and clipping that settles both endpoints remain supported. DWB has
an automatic reduction when its input RF is zero. A declared reduction period
with zero months is an input error.

For a beneficiary subject to the maximum, the pre-offset age-adjusted
amount must also be settled: it enters the 203(a)(5) savings-clause total
and may affect Parisi redistribution. An offset that merely hides its
variation in the current payable is insufficient. Outside the maximum,
an equal payable can be supported with any uncertain intermediate value
labelled as a diagnostic, preserving earlier notes. All input errors are
checked before these refusals; refused rows and weights remain in every
denominator and required totals block.

The review's cohort-1912 spouse, no own benefit, PIA $1,000, maximum $1,500
and RF1 formerly paid $496.50 ($496 whole dollars). The corresponding
widow with RF1/period 60 formerly paid $995.20 ($995 whole dollars).
Neither is a known historical payment. Both now refuse with the new reason
and retain weight 7/3. No replacement historical dollar figure is imputed.
The 356,400-cell conformance lattice is unchanged; the new executed
historical witness makes the separate refusal denominator 28.

Invariant 22 extends historical coverage to every reduced auxiliary role:
for each cohort and role, refuse exactly when pre-1978 entitlement is
possible under the declared coverage boundary and the conservative
missing-money bounds leave a relevant amount unsettled. The role/cohort
property, invalid-input property, settled-care and zero-excess differentials,
RIB-LIM exception, denominator checks and savings-clause regression execute
this contract. The envelope is deliberately conservative; it does not
certify a tight set of all possible dated histories. Narrower historical
support needs dated entitlement and reduction-money evidence.

### Reading taken: DWB after January 1984

Source conflict `us:oasdi-dwb-1984-pre-1978-history`, decided October 23,
2026 (specific over general). The broad instruction in RS 00615.005C.2 is
"all cases involving single entitlement to actuarially reduced benefits
prior to 1/78". In contrast, RS 00615.301B.1.e says "all disabled
widow(er)s under age 60 receive .715 of the full unreduced WIB for 1/84 and
later". RS 00615.005A.7 also states that the 1983 amendments "Eliminated
the additional reduction for the period between age 50 and age 60", and RS
00615.310B.3 says DWB entitled before 1/84 "had their benefits recalculated
effective 1/84 as if the reduction for the period prior to age 60 did not
exist." The specific DWB rule governs the general pre-1978 method: from
January 1984, every month in which a disabled widow(er) is under 60 is paid
.715 of the unreduced WIB whatever the entitlement date. G applies it to
every payment month in a year before the SSA birth cohort can attain 60
(cohort year plus 59 or earlier); in the year it can attain 60 the birth
month decides and is not supplied, and from 60 the money history governs
again. Those months keep `reduced_benefit_history_before_1978`, except where a
declared period's missing months prove that the first entitlement came after
1977. Before the year in which the cohort can attain 62,
one missing month proves it. From that year until the cohort can attain full
retirement age, more than 24 do. After that no count proves it. For
cohort 1927 in January 1984, with invented PIA and unreduced rate $1,000,
G now pays $715.00 ($715 whole dollars); in 1987 the row is refused and
keeps its weight. `test_historical_dwb_under_60_takes_the_specific_fixed_rate`
pins the texts and amounts, and the Hypothesis property
`test_historical_dwb_is_settled_exactly_before_the_cohort_can_attain_60`
checks, for cohorts 1912-1927 and payment years 1984-2000, that every
under-60 year equals a post-1977 cohort's computation exactly and every
later year refuses. The earlier $715 surviving-divorced child-care
regression remains supported.

Dual-entitlement snapshots also lack dates and earlier money history.
RS 00615.250 gives the current reduced-excess procedure and refers to
RS 00615.005F for subsequent adjustments, but the captured .005 has no
section F. The implementation conservatively refuses an unsettled old
auxiliary history; a zero reduced excess stays supported. It does not
claim that the conservative interval identifies a particular historical
dual-entitlement amount. Expanding that historical surface is not in scope.


### Refused: historical dual entitlement (sources silent)

RS 00615.005C.2 explicitly describes "single entitlement". RS 00615.020
states "Method C - First benefit calculated independently; reduce excess
of second benefit for age (if larger)." Applying that instruction directly
to the current excess suggests the modern calculation even for an old
cohort with an unreduced own benefit. The historical instruction instead
leaves the dated reduction-money history unresolved. RS 00615.240 explicitly
retains historical treatment for spouse-before-RIB awards: "For initial
entitlement to the reduced benefit prior to 1/78, separately reduce any
increases before 1/78 but apply the basic formula for post 1977 increases
in PIAs or spouse's original rate." That text does not settle every
own-first sequence.

For an invented cohort-1912 spouse with unreduced own RIB $400, spouse OB
$500 and auxiliary RF1, the current method-C reading pays auxiliary
$99.30 ($99 whole dollars), with own $400. Method C applies only if the own
benefit was a DIB or an early RIB when the spouse benefit began
(402(q)(3)(A)); an unreduced RIB that began after the spouse benefit is
method B, $496.50 − $400 = $96.50 ($96), which the inputs cannot tell
apart either. The conservative implementation
refuses `reduced_benefit_history_before_1978`, retaining the row and weight;
it does not assign a different historical dollar amount. The source-quote
test executes that alternative and the cohort-1916 control side by side
with the historical refusal.

Refusal kept (October 23, 2026), logged as
`us:oasdi-dual-entitlement-pre-1978-history`: the sources are silent, so
the refusal is safe. RS 00615.005C.2's money method covers single
entitlement only; RS 00615.250 sends subsequent adjustments to RS
00615.005F, which the captured section does not contain; RS 00615.240
settles spouse-first awards but still needs the dated pre-1978 increases.
No statute or regulation in the captures fixes the own-first historical
amount, and the inputs carry no dated money history in any case.


## Fix round 9 of October 15, 2026

Verification class: statutory conformance on invented inputs and captured
source text only. This round admits input-error classification and
consistent refusal selection for the existing G surface. It introduces
no population, behavioral or forecast claim and no new monetary rule.

### Validate schema-declared input before deciding coverage

The design's §6 and §7 require valid unsupported family rows to remain in
coverage denominators. An invalid row is not a coverage observation.
The common validation layer therefore checks every public input field
before any coverage decision: the worker description, direct snapshot,
own benefits, beneficiaries, household records, conditions, payment month
and the guards' constructor inputs, mapping and expected month. It checks
the declared types and value ranges,
including exact enum classes and integers that exclude booleans, then the
existing date, cohort, role, amount and cross-record consistency rules.
Those existing rules derive from 202(q), 202(w), 203(a)(2) and 203(a)(5),
with the captured POMS instructions cited above; this refactor adds no
statutory eligibility or payment rule.

The review supplied two invalid families that previously produced a
coverage refusal and advanced a monthly guard. One mixed
`RecordCondition.ADMINISTRATIVE_FINALITY` with a `BeneficiaryCondition`
inside record conditions. The other supplied `birth_year=True` for a
widow. Each now raises `InvalidFamilyInput` before a refusal can be
selected, so its weight 7/3 is never counted and no guard changes.
The malformed-input properties extend this assertion to one-field
corruptions across the entire declared input surface, preserving the
valid seed families and the earlier input-before-refusal controls.

Calendar and cohort years use the representable calendar range 1–9999.
Guard advancement checks the successor month before changing protection
or history; December 9999 therefore raises an input error atomically.
`test_terminal_calendar_month_errors_leave_every_guard_unchanged` exercises
supported and refused computations through both guarded routes. Outcome
keys, weights and callbacks are checked before invoking computation.
Wrong-type errors remain catchable as `TypeError` for existing callers,
and also inherit `InvalidFamilyInput`, so every malformed declaration has
the same input-error contract. Monetary fields retain their documented
conversion to exact fractions; no valid numerical representation changes.
Whole-dollar AIME accepts an int or an integral Fraction, retaining the
existing direct/built DIB differential's exact representation. Booleans
and fractional-dollar AIME remain invalid.

| Configuration | Result in round 9 |
| --- | --- |
| Wrong enum class in a condition collection, boolean in an integer field, or another malformed input field | `InvalidFamilyInput`; no outcome, denominator contribution or guard advancement |
| Valid existing supported family | Existing exact payment and whole-dollar fields |
| Valid existing unsupported family | Existing refusal reason, with its row and weight retained |
| Retirement record, eligibility 1982, zero PIA/maximum/own benefit and `NON_AIME_FORMULA_PIA` | `eligibility_before_1983` on every route |

The last row previously selected `eligibility_before_1983` for a direct
snapshot and `non_aime_formula_pia` for a built snapshot. Both now use one
record-refusal order: eligibility before 1983, conditions sorted by their
values, then historical DIB entitlement. The pre-1983 boundary remains a
coverage limit; this change only makes reason selection independent of
construction style. Invariants 23 and 24 above state the new executed
contracts. The extended round-8 differential includes historical cohorts
and combined conditions, comparing exact refusal reasons as well as
supported payment fields.

### Correct the disabled-widow pinpoint citation

The captured RS 00615.301 places the instruction that disabled widow(er)s
under age 60 receive .715 of unreduced WIB from January 1984 under
B.1.e, "Additional reduction for months prior to age 60". Both the
module documentation and the earlier judgment item now cite
RS 00615.301B.1.e. The separate RS 00615.310B.3 provision remains
"1/84 DWB Recalculation". The regression
`test_disabled_widow_instruction_is_under_captured_b1e_and_b3_is_separate`
checks each quote within its actual captured HTML section, and
`test_disabled_widow_citation_matches_capture_in_design_and_module`
checks both documentation locations while retaining the .310 citation.
The corrected pinpoint does not settle the historical DWB interpretation
already listed under "Needs Max's judgment" and changes no amount.

### Not in scope

The round changes no supported monetary formula, historical support
boundary, source capture or protected evidence artifact. The earlier
historical DWB and dual-entitlement judgment items remain open. No new
statutory reading is selected.


## Fix round 10 of October 16, 2026

Verification class: statutory conformance. Admitted scope remains supported
invented and captured statutory cases only; no population, behavioral or
forecast claim. No supported amount, statutory formula, refusal code or
source capture changes.

### Validate objects and every exported helper

All public input dataclasses validate at construction, including
`dataclasses.replace`. Result construction was validated in round 10;
round 11 below restricts it to G and rejects public replacement or copying. Result validation covers nested rows,
nonnegative finite dime amounts, whole-dollar pairs, exact enums and
booleans, calendar years, nonempty identifiers, and payment and denominator
identities. Mappings are copied to immutable views. A refusal requires an
`UnsupportedReason`, never a similarly named `BeneficiaryCondition`.
These are the design's §6–7 input/coverage distinction and the existing
202(q), 203(a), 215(g) and exact-arithmetic rules, not new entitlement rules.

The review's malformed refusal, `beneficiaries=None` result replacement,
and negative `record_total` replacement now raise `InvalidFamilyInput`
at construction. Aggregates defensively validate all rows before counting
or deciding whether coverage blocks a total. A malformed later row cannot
be hidden by an earlier valid refusal.

The exported maximum, COLA, age, rounding, redistribution and aggregate
helpers apply the same error class. Boolean PIA with eligibility 1982
raises before `eligibility_before_1983`; no weight 7/3 enters a denominator.
`applicable_cola_percents` revalidates calendar fields and all supplied
COLA entries before its coverage check. Signed dime rounding remains
supported for internal residual calculations; payable amounts and weights
remain nonnegative. Existing exact-number conversions remain supported.
Consumed parameter series also validate their shape, year keys and finite
nonnegative values before coverage; a negative delayed-credit rate can no
longer decrease an old-age benefit. Missing observations keep their
documented lookup error. The two prior tests requiring precisely the base
`ValueError` now require
precisely its `InvalidFamilyInput` subclass; their diagnostic checks remain.
Earlier widow-period tests now include construction inside their existing
invalid-input assertions. Their full cohort/month domains and supported
payment assertions remain unchanged.

`SavingsClauseGuard.admit` and `.evaluate` validate the complete nested
result or refusal before carrying protection, recording history or
advancing the month. Invalid input leaves all guard attributes unchanged.
A valid unsupported month still advances and retains its row and weight.
`admit` preserves its return-identity contract while storing the validated,
normalized copy in its history; changing the caller's original object cannot
poison a later month. No 203(a)(5) interpretation changes.

| Configuration | Result |
| --- | --- |
| Malformed public declaration, result, refusal, helper argument or nested outcome | `InvalidFamilyInput`; no observation, denominator contribution or guard change |
| Existing valid supported configuration | Identical exact and whole-dollar payments |
| Existing valid refused configuration | Identical `UnsupportedReason`, retained row and weight |

### Bind registry citations to their captured sections

RS 00615.768's two examples now cite F.1 and F.2, under the captured
`F. EXAMPLES`, instead of E.1 and E.2. The zero-payable spouse example
retains PIA $400, maximum $650, own $100, standard shares $83.30 and
redistributed child shares $125. The partial-payable child example retains
PIA $600, maximum $900, own $120, partial payable $30 and redistributed
rate $270. All six and five quoted figures remain unchanged.

The same audit corrects RS 00615.736B.3 labels: captured example 1 includes
both the 1979 and 1981 formulas; the next two registry cases are examples
2 and 3. The amounts and the pre-1982 historical upward-rounding refusals
remain unchanged. Every registry entry now checks its actual section
heading and boundaries, in addition to the existing figure, byte-hash,
source-erratum and monetary checks. Regeneration changes only the report's
registry file hash; its invented classification counts remain identical.

### Not in scope

No new module, population data, source retrieval, monetary rule or
statutory interpretation is introduced. Earlier Needs Max's judgment
items and rulings d1418 and d1338 remain unchanged. Input constructor
checks establish structural validity. Round 11 below closes the separate
result-provenance gap by admitting only sealed G computations. Calendar, cohort and
family rules that require a parameter bundle still run at the entry point.

## Fix round 11 of October 16, 2026

Verification class: statutory conformance. Admitted scope remains supported
invented and captured statutory cases only, with no population, behavioral,
payment-timing or forecast claim. This round changes no supported dollar
amount, source capture, refusal code or statutory interpretation.

### Seal computed results and coverage outcomes

`BeneficiaryBenefit`, `FamilyBenefits`, `HouseholdBenefits`, `FamilyOutcome`,
`FamilyDenominator` and `FamilyConfigurationUnsupported` now require G's
private construction capability. Public direct construction,
`dataclasses.replace`, `copy.copy` and `copy.deepcopy` raise
`InvalidFamilyInput`, even when the supplied fields look consistent. Input
declarations remain constructible and replaceable. Public result fields
and dataclass equality remain available. Round 13 removes serialization:
every pickle protocol and `copyreg` path raises `InvalidFamilyInput` for
sealed values. Persist declared inputs and recompute the result. This is
an API provenance contract, not a security boundary against Python code
accessing private internals.

Each seal binds the object identity and a type-sensitive immutable snapshot
of its fields, including nested results. Every coverage, savings-clause,
weighted-total, household-total and report consumer requires an unchanged
seal. Altered or unsealed results raise before contributing a denominator
row or changing guard state. The guard retains its own detached sealed
history, so bypassing frozen fields on a caller's old result cannot change
the next month's protection. Valid refusals retain their reason, row and
weight. The conformance report's supplemental witnesses also go through
`evaluate_family`, which verifies refusal provenance.

Sealing retains field validation and adds the derivable identities:
auxiliary payable is `max(0, age_adjusted_rate - own_benefit)` under
202(k)(3)(A); original, standard, redistributed and counted amounts obey
203(a)(4) and the original-benefit caps; outside beneficiaries consume no
maximum under 203(a)(3)(C); non-entitled beneficiaries have zero auxiliary
rates; available maximum, original-benefit totals, binding and redistribution
flags, proportional standard shares, subject totals and payment totals
reconcile. Whole-dollar pairs still follow 215(g). A widow's child-in-care
floor can exceed her own proportional share (RS 00615.340/.010), so no false
`age_adjusted_rate <= family_maximum_rate` bound is imposed.

The review's minimized invented case has a retired-worker PIA of $1.10,
maximum $1.90 and two children. Each child's share is $0.40 and the January
record total and protected total are $1.90. February's PIA is $1.20 with the
same maximum; dime rounding gives $0.30 to each child and total $1.80. The
unchanged 203(a)(5) guard refuses February, leaving one supported and one
refused row. Replacing one January child's age-adjusted rate with zero while
retaining its $0.40 payable now raises `InvalidFamilyInput`. These invented
figures are executable counterexamples, not figures attributed to SSA.

### Use one role and record compatibility table

The same immutable table governs beneficiary declarations, family validation,
seal-time role checks and `original_benefit`, the sole exported helper with
both role and record-kind arguments. The table follows 202(b)-(h):

| Roles | Record kinds | Role-specific original-benefit arguments |
| --- | --- | --- |
| Spouse, spouse with a child in care, divorced spouse | Retirement, disability | Neither alternate basis nor parent count |
| Child | Retirement, disability, survivor | Neither alternate basis nor parent count |
| Widow(er), surviving divorced spouse, and a disabled one of either | Survivor | Optional basis at least the death PIA, under 202(e)/(f)(2)(B)-(C) |
| Mother/father | Survivor | Neither alternate basis nor parent count |
| Parent | Survivor | Optional count one or two, under 202(h)(2), RS 00209.015 |

An omitted or `None` parent count means one for a parent. Supplying a count
for any other role is invalid; the family computation passes the count only
to parents. A non-widow basis is invalid even if it equals the PIA. The
review's widow/retirement helper call and child/survivor call with PIA $1,000
and basis $2,000 now raise `InvalidFamilyInput` rather than returning $1,000
and $750. Compatible calls keep precisely the family entry point's original
benefit, including parent, widow-basis and dime-rounding cases.

| Configuration | Result |
| --- | --- |
| Unchanged result or refusal produced by G | Existing payments, coverage and denominator behavior |
| Public result/refusal construction, replacement or copying | `InvalidFamilyInput`; no coverage refusal code |
| Unsealed or altered result at any consumer | `InvalidFamilyInput`; no row, weight or guard change |
| Incompatible role/record, non-widow basis or non-parent count | `InvalidFamilyInput` before any coverage refusal |
| Existing supported or refused statutory configuration | Same amount or `UnsupportedReason`, with every refusal retained |

### Executed invariants

27. **Computed-result provenance and accounting closure.**
    `test_only_g_computation_can_construct_results` and
    `test_property_public_copy_cannot_create_sealed_outputs` cover all six
    sealed types. `test_every_consumer_rejects_unsealed_or_altered_results`,
    `test_property_changed_outcome_never_counts_or_advances` and
    `test_report_witnesses_require_sealed_refusals` cover consumers and
    denominator/guard atomicity. `test_guard_history_is_detached_from_caller_result`
    and `test_review_altered_age_rate_cannot_lower_savings_clause_protection`
    preserve the protected total and coverage counts.
    The sealed accounting property,
    `test_property_seal_time_reconciles_family_accounting`,
    `test_property_seal_time_bounds_beneficiary_rates`,
    `test_seal_time_reconciles_binding_and_proportional_rates` and
    `test_seal_time_rejects_inconsistent_computed_payable` execute monetary
    identities independently of the public construction barrier.
    Round 13's serialization-denial tests reject every pickle protocol;
    `test_derived_public_totals_and_status_require_unchanged_seals`
    protects computed properties. Earlier control assertions remain, with
    valid outputs obtained from public computations and comparison-only
    replacements expressed as comparisons over every public field. The earlier
    guard-history control now explicitly rejects changing a computed PIA
    from a Fraction to an equivalent numeric string; it retains both the
    return-identity and detached-history assertions on a genuine result.
28. **Role/record and argument equivalence.**
    `test_every_exported_role_record_helper_has_a_compatibility_property`
    inventories exports. Hypothesis over each of the 27 role/record pairs
    in `test_role_record_helpers_match_family_original_amounts_or_input_errors`
    proves invalid-before-refusal and exact helper/family/independent-share
    agreement (zero tolerance). `test_every_nonwidow_basis_is_invalid_in_helpers_and_family_declarations`,
    `test_parent_count_is_invalid_for_every_nonparent_role`,
    `test_widow_basis_below_pia_is_invalid_on_every_route` and
    `test_two_parents_do_not_pass_their_count_to_other_survivor_roles`
    execute the applicability, basis-bound and mixed-family properties.

### Judgment items and scope (as of this round)

No new statutory choice arises. All earlier judgment items, conservative
refusals, source-erratum controls and rulings d1418/d1338 remain unchanged.
(The October 23, 2026 readings pass, at the end of this note, has since
decided or re-framed every judgment item.)
This round does not implement savings-clause raised payments, new family
configurations, new sources or real-data processing.

### Existing property counterexample found by the full gate

The full gate found an unstated premise in
`test_a_reduced_joiner_after_a_cola_is_refused_iff_the_total_falls`: it
unconditionally admitted the intervening COLA month. Hypothesis minimized
the case to a survivor PIA $2.00, maximum $3.30, two unreduced widows and a
mother/father. Their rates are $1.20/$0.90/$1.20. A 5% COLA gives PIA $2.10
and maximum $3.40, but proportional dime flooring gives
$1.20/$0.80/$1.20, a total of $3.20. The guard correctly refuses under the
existing 203(a)(5) reading. The reviewed head and current implementation
were executed side by side and produce identical amounts and refusal.
This is an intended rounding counterexample to the test's admission premise,
not a changed supported amount or a new statutory default.

The same property now includes this reduced case as a Hypothesis `example`.
Every original joiner-month assertion remains for admitted COLA months.
The additional branch verifies the earlier PIA increase, qualifying maximum,
actual decline, exact protected total and continuing refusal after the joiner.
No generated case is discarded or weakened to make the property pass. This
extends invariant 9's executed coverage without adding a collected test node.

## Fix round 12 of October 16, 2026

Verification class: statutory conformance. This integration admits only
invented and captured statutory cases, with no population, behavioral,
payment-timing or forecast claim. It changes no statutory amount, refusal
reason or source capture. It preserves the round-11 construction contract
while integrating the merged R2 and R3 implementations.

### Shared provenance and layer boundaries

`track_b/_provenance.py` holds one package-private capability and the declared
result and refusal classes. G, R2 and R3 use that same capability internally;
it is never a public constructor parameter or exported API. Direct
construction, `dataclasses.replace`, `copy` and `deepcopy` of computed results,
refusals, outcomes and denominators raise `InvalidFamilyInput`. The seal
binds exact type, object identity and recursively captured field values,
including nested results, mappings and sets of credited months. Round 13
prohibits pickling and removes restoration helpers. Persistence stores
declared inputs and recomputes results. This remains an API contract, not a
security boundary against private Python internals.

There is one catchable refusal family and one declared reason enum per layer:

| Layer | Declared refusal class | Exact reason enum |
| --- | --- | --- |
| G | `FamilyConfigurationUnsupported` | G `UnsupportedReason` |
| R2 | `RETConfigurationUnsupported` | `RETUnsupportedReason` (also available under R2's original `UnsupportedReason` alias) |
| R3 ARF | `ARFConfigurationUnsupported` | `ARFUnsupportedReason` |
| R3 recomputation | `RecomputationConfigurationUnsupported` | `RecomputationUnsupportedReason` |

All classes retain code `FAMILY_CONFIG_UNSUPPORTED`. Each evaluator catches
this common family, including a genuine upstream refusal, without recasting
its reason. Each declared class accepts exactly its bound enum at its
private computation boundary. Metadata and input errors raise before a
callback can produce a coverage row.

`count_family_outcomes` is the sole denominator implementation. It accepts
sealed `FamilyOutcome`, `RETOutcome`, `ARFOutcome` and
`RecomputationOutcome` rows, checks provenance before counting, rejects
duplicate keys, and retains every refused row and weight, including zero
weights. `count_arf_outcomes` and `count_ret_outcomes` delegate to it;
`RETDenominator` aliases `FamilyDenominator`. Counts and weights partition
exactly into supported and refused totals and the per-reason inventory.

The result boundary is narrower than the denominator boundary. Each evaluator
accepts only its own exact result type and unchanged seal. `apply_arf` also
checks a prior `ARFResult` before using its claim as an input. G household
aggregation, its money totals and the 203(a)(5) guard accept only G results;
G money totals accept only G outcome envelopes. R2 and recomputation money
aggregates likewise require their own outcomes. The guard and G conformance
report's refusal inventory accept only G's exact refusal class and reasons.
None of the common denominator machinery converts an ARF or recomputed PIA
into a family payment.

Seal-time identities retain G's 202/203 accounting. R2 validates the existing
203(b)/(f) gross/net/deduction and final/provisional reconciliation identities.
R3 validates the 202(q)(7) credited-month and benefit identities and the
215(f)(4) recomputation threshold. The original supported/refused tables and
all existing statutory readings remain in force; malformed provenance is an
input error with no coverage reason code.

### Executed cross-layer invariants

29. **Exact refusal binding and retention.**
    `test_each_refusal_has_one_exact_layer_reason_enum` and
    `test_every_evaluator_retains_a_genuine_refusal_family` exercise every
    layer and evaluator. `test_g_guard_and_report_reject_sibling_refusal_reasons`
    preserves G's reason inventory and guard boundary.
30. **One conserved, order-independent denominator.**
    `test_common_denominator_partition_order_and_layer_counter_differential`
    generates weights with Hypothesis, compares all counters with zero
    tolerance, reverses row order and verifies exact count/weight partitions.
    `test_common_counter_rejects_unsealed_or_altered_outcomes` covers every
    layer. Duplicate-key rejection and zero weights retain their existing
    semantics.
31. **Provenance and serialization closure.**
    `test_all_layer_outputs_require_the_shared_private_capability` and
    round 13's cross-layer serialization tests cover construction, copying
    and pickle denial. The shared
    tests also mutate nested credited months and transplant a seal to a
    different object. Existing round-11 Hypothesis tests continue to execute
    G's accounting and detached guard-history invariants.
32. **Layer-specific monetary admission and input-error atomicity.**
    `test_g_money_consumers_reject_other_layer_results_and_outcomes`,
    `test_invalid_evaluator_metadata_precedes_computation` and
    `test_invalid_computation_is_never_a_denominator_row` keep the money
    boundaries and invalid-before-coverage ordering. R2 and R3's design notes
    name their result/accounting property tests and evaluator checks.

### Widow and entitled CDB regression

The existing R2 binding-survivor-maximum case now explicitly attests
`child_in_care=False`, the assumption behind its original expected amounts.
All original assertions remain. The positive-care reading names the entitled
child (`child_in_care="cdb"`), as required by G's input schema. Both readings
compute widow $796.40, entitled CDB $0 and a binding maximum, and both retain
R2's `deduction_before_reduction_part_b` refusal. Boolean `True` is separately
pinned as `InvalidFamilyInput`; it does not name an entitled child. No care
rule or money reading is changed (202(q)(5)(D); RS 00615.340/.010).

### Source seal, judgment and scope

G, R2 and R3 were already excluded from the historical birth-evidence source
seal. The private provenance module is added to that same exclusion tuple
and its test mirror, and to the Track B module set whose disjointness from
the birth-evidence import graph is checked. No historical production source
or committed run is changed.

No new statutory interpretation needs Max's judgment. Earlier open judgments
and rulings remain as documented. The G conformance report must regenerate
byte for byte; all captured-source hashes and worked-example assertions stay
unchanged. This integration does not expand statutory coverage or implement
monthly assembly I.

R2's `GraceYearDecision` is also sealed computation evidence: it determines
protected months and therefore money under 203(f). `RETBeneficiary`,
`RecordYear` and `apply_ret_year` validate both final and estimated grace
evidence before coverage checks, including evidence altered after an input
record was constructed. `GraceYearState` remains a constructible declaration
of starting history. `test_every_ret_admission_rejects_invalid_grace_evidence`
and the grace serialization-denial and tamper-rejection property execute
this boundary. Seal-time validation tests call the private computation
capability explicitly to reconcile grace categories, eligible/protected
months and carried history; no public restoration path exists.
Malformed or deleted result fields are likewise input errors, as exercised by
Hypothesis `test_deleted_outcome_fields_are_input_errors`.

## Fix round 13 of October 16, 2026

Verification class: statutory conformance. Admitted scope remains invented
and captured statutory cases, with no population, behavioral or forecast
claim. No amount, refusal code, source capture or published worked example
changes in this round.

### Detached guard history and public snapshots

`SavingsClauseGuard` copies each admitted result and each skipped calendar
month into private history. Its calendar properties and `protected_total`
return fresh values. Caller-held objects can therefore be altered with
`object.__setattr__` without changing subsequent continuity, the protected
total or any coverage decision. `evaluate` also copies the outcome weight
before invoking the computation, so a callback cannot change an already
validated weight or create a metadata error after the guard has advanced.
Guard subclasses and uninitialized guards
are invalid inputs. Guards cannot be copied or serialized; persisted work
stores declared inputs and recomputes the monthly path.

The reviewer's invented January–March case gives a January retirement PIA
of $1.10, maximum $1.90 and one child's total of $1.60, with no binding
maximum. February adds a second child and totals $1.90 under a binding
maximum. March raises the PIA to $1.20 with the same maximum and totals
$1.80. Altering the returned February `next_month` snapshot to March cannot
skip February. Supplying March at that point raises `InvalidFamilyInput`.
After admitting February, March retains its $1.90 protection and its
`savings_clause_403a5` refusal (203(a)(5); POMS RS 00615.801B.2). Explicitly
skipping February retains the existing `savings_clause_history_unknown`
reading. No amount or savings-clause interpretation changes.

### COLA rounding counterexamples

The available formula maximum is monotone under a COLA, but separately
dime-rounded proportional shares can sum to less (215(i)(2)(A)(ii);
203(a)(4); POMS RS 00615.756). Two invented witnesses now replay the
reviewer's exact draws through the corrected formula-maximum property:

| Family and COLA | Before | After |
| --- | --- | --- |
| Two unreduced widows and a mother/father; eligibility 2026; 2.3% COLA | PIA $4.40, maximum $6.60; shares $2.40/$2.40/$1.80; total $6.60 | PIA $4.50, maximum $6.70; shares $2.40/$2.40/$1.70; total $6.50 |
| One parent and three children; eligibility 2025 PIA $17.10, prior COLA 6.5%; additional COLA 0.6% | PIA $18.20, maximum $27.20; shares $7.30/$6.60/$6.60/$6.60; total $27.10 | PIA $18.30, maximum $27.30; shares $7.20/$6.60/$6.60/$6.60; total $27.00 |

Both later months are refused under the unchanged 203(a)(5) guard, and both
refused rows and their full weights remain in the denominator. Parents are
now included in the general survivor-beneficiary generator. No previously
generated case is discarded by the corrected assertion. The widows'
original benefits are $4.40/$4.40/$3.30 before and $4.50/$4.50/$3.30 after;
whole-dollar payments sum to $5 in each month. The parent's family has
original benefits $15.00/$13.60/$13.60/$13.60 before and
$15.00/$13.70/$13.70/$13.70 after; whole-dollar payments sum to $25 in each
month. These invented examples pin the pre-whole-dollar total protected by
the guard, as well as the separate whole-dollar payment fields.

### Executed guard invariants

33. **Detached state and decision determinism.**
    `test_guard_every_public_snapshot_is_detached` mutates all five public
    properties and compares the next decision with an unmutated twin.
    `test_guard_admitted_objects_cannot_change_later_decisions` does the
    same for constructor inputs, admitted and evaluated results, skipped
    months and PIA arguments.
    `test_guard_detaches_weight_before_calling_computation` mutates the
    caller's numeric weight inside the callback and preserves the original
    denominator weight. `test_review_next_month_mutation_cannot_skip_qualifying_february`
    pins continuity and exact protection. Numeric-subclass rejection or
    canonicalization is pinned by
    `test_review_live_fraction_cannot_change_qualifying_pia_increase`.
    `test_guard_rejects_uninitialized_instances_at_every_public_entry`,
    `test_guard_rejects_undeclared_subclasses` and
    `test_guard_denies_copy_and_serialization` cover uninitialized state,
    subclasses, shallow/deep copies, every pickle protocol and `copyreg`.
34. **Available-room monotonicity, exact protection and denominator retention.**
    `test_formula_maximum_colas_preserve_available_room_and_guard_contract`
    generates every family kind, parents included, and checks monotone
    available room, exact protection after a qualifying PIA increase,
    refusal exactly when a governed total falls, and exact count/weight
    partitions. `test_review_formula_cola_rounded_decline_exercises_property`
    pins both reviewed rounding witnesses. These are intended violations of
    rounded-total monotonicity; they are not amount regressions.

### Supported and refused configurations

| Configuration | Result |
| --- | --- |
| Unchanged monthly path and supported family | Identical amount and guard decision |
| Altered caller-held input or returned guard snapshot after admission | Identical later decision to an unmutated twin |
| Attempt to omit a month through a changed snapshot | `InvalidFamilyInput`; guard remains at the required month |
| Qualifying PIA increase and lower governed rounded total | Existing `savings_clause_403a5` refusal; full denominator row and weight retained |
| Skipped qualifying history | Existing `savings_clause_history_unknown` refusal |
| Uninitialized/subclassed guard, guard copying or guard serialization | `InvalidFamilyInput`; no coverage refusal code |

### Judgment items and scope (as of this round)

No new statutory interpretation is selected. Earlier judgment items and
conservative savings-clause readings remain unchanged. This round does not
implement raised savings-clause payments, monthly assembly I, new source
captures or population processing.

### Shared declaration and result boundaries

Verification remains statutory conformance on invented and published cases.
These changes alter input admission and object ownership, without changing
any monetary formula, supported statutory configuration, or refusal reason.
The unchanged Act 203/215 computations are still exercised by the complete
conformance report and the R2/R3 differential against `origin/master`.

G, R2 and R3 use `_provenance._exact_number` for exact numbers. Numeric
subclasses are rejected rather than retaining caller-defined arithmetic;
`bool` is rejected in numeric slots. Accepted money is a fresh built-in
`Fraction` whose numerator and denominator are validated built-in integers.
Seals store those integer components, never the caller's live number.
Integer calendar and count slots retain their strict built-in integer types.
The boundary also rejects text and collection subclasses; declared enums
retain their exact enum identities. Existing float parameter encodings are
preserved before each layer's statutory cross-check.

Every public calculation rebuilds the complete declared input tree through
its constructors before considering coverage. Registered declaration classes
reject subclass construction. Nested inputs and defaults are rebuilt before
constructor logic can inspect them. The external `SSAParameters` class has
no validating constructor, so the shared boundary additionally checks every
field's declared structure and finite numeric encodings, including unused
fields. Each layer retains its existing statutory range checks. An invalid
alteration raises `InvalidFamilyInput`; a valid alteration computes exactly
as a fresh declaration. It creates no refusal or denominator row merely
because some other field requests an unsupported configuration.

All sealed results, refusals, outcomes and denominators reject every pickle
protocol, `__reduce__`, `__reduce_ex__`, and the `copyreg` state path with
`InvalidFamilyInput`. Restore helpers were removed. To persist work, store
declared inputs and recompute. Tests of internal accounting validation call
the private computation capability explicitly; that capability is not a
public input or persistence API. Uninitialized refusals are checked for a
seal before their reason is read. A refusal with another layer's reason
cannot become a counted row.

`FamilyBenefits.by_id()` and R2's beneficiary-ledger accessor return detached
sealed rows. Altering those snapshots cannot change the original result.
Direct mutation of a sealed result or its fields still invalidates that
result at every consumer. R2 and R3 are functional computations: declarations
used to carry state are rebuilt on the next call, and no hidden controller
retains caller-owned history.

The additional executed invariants are:

- Numeric admission is canonical or rejected, and mutation of the original
  number cannot change weights, sums, denominators or guard decisions:
  `test_mutable_weight_cannot_change_denominator_or_aggregate`,
  `test_builtin_fraction_inputs_are_detached_before_admission`,
  `test_g_numeric_arguments_canonicalize_or_reject_mutable_subclasses`,
  and the complete SSA numeric-leaf matrix.
- No sealed value can be serialized: the all-type/all-protocol audit,
  `test_sealed_values_reject_every_pickle_protocol`, and
  `test_arf_1959_1960_pickle_patch_is_blocked_at_serialization`.
- Invalid declared fields precede coverage, while valid altered inputs agree
  with freshly constructed declarations: the G round-10 argument/field
  matrix and the round-13 R2/R3 field and Hypothesis mutation matrices.
- Every public result accessor validates provenance; detached row accessors
  leave the original result unchanged when their returned row is altered:
  `test_every_result_accessor_rejects_unsealed_public_fields`,
  `test_family_by_id_returns_detached_beneficiary_rows`, and
  `test_ret_beneficiary_accessor_returns_detached_sealed_rows`.
- Uninitialized, subclassed, changed or wrong-layer sealed evidence never
  enters a denominator: the all-sealed-type audit, nested-row properties,
  `test_uninitialized_refusal_is_an_input_error`, and round-12 cross-layer
  accounting properties.

No new statutory interpretation needs judgment. Existing d1418/d1338
boundaries and the judgment items elsewhere in this note remain unchanged.

The external SSA parameter boundary checks each raw field through its
schema before building the owned snapshot. Custom mappings are rejected
before their iteration methods can run.
`test_ssa_parameter_validation_checks_the_actual_mapping_snapshot` pins this
case. Raw condition elements in grace, ARF and recomputation are validated
before set deduplication; equality with a legal enum does not admit another
type. These are input-contract checks and change no statutory amount.

Malformed recursive declarations and sealed-state trees also raise
`InvalidFamilyInput`. This includes a declared numeric field pointing back
to its enclosing declaration, a COLA list containing itself, a denominator
mapping pointing to its denominator, and a sealed outcome weight pointing
to its row. Mapping traversal that produces an unhashable key is likewise
an input error. The translation is confined to declared-tree reconstruction
and seal-payload validation: an error raised by the computation callback
still propagates as a programming error. No coverage refusal or denominator
row absorbs these malformed inputs.

The executed invariant is that malformed traversal cannot bypass the shared
input-error contract, independently of the statutory layer.
`test_cyclic_declared_number_is_input_error`,
`test_cyclic_cola_collection_is_input_error`, and
`test_cyclic_denominator_state_is_input_error` pin the minimized G cases.
`test_cyclic_r2_r3_declarations_are_input_errors_before_refusal` and
`test_cyclic_sealed_rows_are_input_errors_in_every_layer` extend them across
RET, ARF and recomputation.
`test_malformed_mapping_traversal_is_input_error` pins the custom mapping;
`test_callback_recursion_error_remains_a_programming_error` protects the
distinction between malformed input and a computation bug.

The seal snapshot includes the declared result class as well as every field.
Changing an outcome's `__class__` to another layer's declared outcome cannot
reuse the original seal, even when both dataclasses have identical field
names. `test_seal_binds_the_declared_outcome_class` checks every ordered pair
of layers, both supported and refused rows, and generated exact weights.


Type admission uses identity, including numeric leaves, declaration classes,
sealed classes and parameter collection shapes. A numeric subclass whose
metaclass claims equality with a built-in type cannot enter a declaration,
seal or denominator. The existing mutable-number audit now combines that
attack with mutable public state. Its
`test_nested_ssa_and_ret_parameter_numbers_are_rejected_before_refusal`
property pins both the historical-coverage precedence case and a tampered
whole-dollar result field. The complete numeric-leaf and public-argument
matrices use the same stronger fixtures. No statutory amount or refusal rule
changes.


The same identity rule applies to G's condition collections, AIME encodings
and nested outcome-result classes. A custom iterable whose metaclass claims
to be a set cannot drop a condition between validation and construction.
The existing `test_declaration_subclasses_cannot_override_constructor_validation`
cases for `Beneficiary`, `WorkerRecord` and `RecordState` retain their original
subclass assertions and additionally pin this changing-iterator attack.

## Deduction before reduction

Verification class remains statutory conformance on invented and published
cases. `family_benefits_after_deductions(state, beneficiaries, *,
payment_month, params, deductions, households, standalone,
worker_deductions=None)` and `household_benefits_after_deductions(records,
*, payment_month, params, deductions, households, worker_deductions=None)`
implement Act 203(a)(4), first sentence, and GN 02603.020/.040/.050.
Both return the existing sealed family or household result. `deductions`
is a dictionary keyed by beneficiary ID, with `BenefitDeduction(reason,
payable=0, permanent=True)` values. `payable` is an exact nonnegative
`Fraction` after the deduction. `households` maps beneficiary IDs to
nonempty household IDs for the month; every beneficiary must be supplied
when an event is temporary. Ordered beneficiary lists retain their order;
dictionaries retain associations. Types, enum identities and every raw
container entry follow the existing public schema. `worker_deductions`
optionally reserves the number holder's charges against auxiliaries; those
charges do not release room (GN 02603.040B; RS 02501.155B.3.c).
For a spouse's `NO_CHILD_IN_CARE` event the supplied spouse benefit must
be unreduced for age. The captured Act 203(c)(2) says "if a wife or husband
under retirement age" and "and such wife's or husband's insurance benefit
for such month was not reduced under the provisions of section 202(q)".
The captured 20 CFR 404.421(a) says "if he or she is under full retirement
age" and excludes a month when "there is in effect a certificate of election
for him or her to receive actuarially reduced wife's or husband's benefits
for such month". The quotation test checks each phrase verbatim against the
existing hashed Act and CFR captures.

G first uses supplied facts. Positive spouse reduction months exclude this
deduction, irrespective of the age attestation. A beneficiary cohort, an
own-benefit cohort, or a cohort resolved across household records establishes
an FRA-attainment interval. SSA cohorts run January 2 through the following
January 1; age is attained the day before the birthday (RS 00615.003/.010).
The earliest FRA month is January of the cohort year plus FRA months, and
the latest is eleven months later. Before that interval, under-FRA status
is established and no attestation is required. At or after its latest month,
the deduction is invalid. Supplied own delayed-credit months also exclude
under-FRA status (Act 202(w)); own-RIB reduction months persist after FRA
and do not by themselves establish current age. Zero spouse reduction
months establish an unreduced benefit, but do not establish age.

Only if no supplied fact settles age (including a payment month inside the
cohort's FRA interval) must `under_full_retirement_age=True` be supplied.
An explicit false attestation is incompatible with a no-care spouse event.
Contradictory age, age-reduced benefits and declared current care raise
`InvalidFamilyInput` before any family or household refusal and produce no
denominator row. Each entitlement on every household record is checked,
including repeated person IDs. A 1950-cohort spouse in January 2024 cannot
lose its $2 ordinary benefit through a falsely attested no-care event on
PIA $4/MAX $6. A 1960-cohort spouse needs no separate age attestation in
that month. The optional attestation completes missing age information; it
does not override facts G already admits.
Mother/father deductions under 203(c)(3)-(4) have no spouse age condition.

The RS 02501.130 registry example explicitly describes "Their spouse
(age 55)". Both November and December inputs attest under-FRA status on
that supplied premise; the registry loader passes the optional field through.
The capture-quotation test checks the age phrase and retains all published
$83.50 child rates and $83 whole-dollar payments.

| Configuration | Result |
|---|---|
| No events or NH reservations | Exactly the existing family or household result |
| Auxiliary or survivor own earnings deduction, full or partial | Supported |
| Permanent deduction | GN 02603.050C redistribution |
| Estimated own earnings deduction | Same-household increase; other households retain their previous rate |
| No child in care, full deduction | Supported for an unreduced spouse whose under-FRA status is derived or, if unknown, attested; or a mother/father |
| Dual entitlement | Existing Parisi computation, including zero technical rates |
| Workers' compensation offset | `workers_compensation_offset` |
| Prisoner suspension | `prisoner_suspension` |
| Drug-addiction suspension | `drug_addiction_suspension` |
| Foreign work | `foreign_work_deduction` |
| Penalty | `penalty_deduction` |
| Maritime tax | `maritime_deduction` |
| Missing election certificate | `election_certificate_suspension` |
| Concurrent subject number-holder reservations and subject age reductions | `deduction_age_work_interaction` |
| Sole full permanent subject deduction and zero dual rows whose A.1/A.2 compositions change payment | `sole_full_deduction_zero_dual_composition` |
| A partial deduction that can change a child-in-care minimum | `care_minimum_partial_deduction` |
| Combined maxima; multiple auxiliary records | Existing named refusals remain |

The computation first obtains the ordinary G maximum-adjusted rates and
Parisi deductees. For each non-deductee it removes permanent deductees and
same-household temporary deductees from the original-benefit denominator.
The numerator is the available maximum less the applicable deductees'
partial payables and age reductions. The resulting proportional share is
capped at the original benefit and dime-floored before age reduction. A
zero dual rate remains disregarded regardless of another deduction
(GN 02603.050A.2). Explicit dual markers must match the existing own-benefit
declaration and computed payable; they do not apply a second offset.
An `OWN_EARNINGS_TEST` event must withhold a strictly positive amount after
NH reservations. R2 selects events only where its actual own deduction is
positive, including when annual excess is zero. A zero-amount event is
therefore `InvalidFamilyInput` in both public G forms, before event coverage
refusals. It produces no result or denominator row and cannot freeze a
rate, release rounding slack or disable A.1's single-full-deduction rule.
Household and family coverage refusals are held until amount-dependent
input checks finish on every computable record. In the invented survivor
PIA $4/MAX $6 case, a shared child and a unique child each have OB/gross $3
on one record; the shared child also appears on a second record. A unique
child's zero-withholding $3 event is invalid before the household's combined
maximum refusal. The shared child's unsettled maximum cannot mask a
separately derivable input error.

`BeneficiaryBenefit.deduction` records the amount withheld from that row's
age-adjusted gross amount after its own-benefit offset, and
`deduction_reason` records the explicit event. For a number-holder partial
month, `reserved_work_deduction` preserves a non-deductee's prior NH charge
beside its resulting rate. R2 retains the NH amount in its ledger. Exact
partial payables and counted reserves can be fractions of a dime because
R2's pro-rata allocation precedes final whole-dollar check rounding. The
original and redistributed rates remain exact dime multiples. No-deduction
results have zero deduction and reserve fields.

Fixed dual and outside-maximum beneficiaries still bear their NH charges.
Their gross rates stay fixed; their exact `deduction` equals their
`reserved_work_deduction`, with no qualifying `deduction_reason`. The
sealed result permits this equality explicitly. Subject dual payables
reserve the amount remaining after NH charging, because the same NH amount
is already in the global reserve. Outside-maximum NH deductions never enter
that reserve. An outside-maximum own-work event likewise releases no
subject maximum room (403(a)(3)(C); GN 02603.040B; RS 02501.155B.3.c).

The R2 NH-reservation Hypothesis test covers two minimized counterexamples.
PIA $600/max $900, a spouse with own RIB $10 and two children gives ordinary
auxiliary rates $90/$105/$105. NH excess $600 leaves each auxiliary $60;
a child's own $30 deduction raises the other child to $90 and leaves the
spouse $60. A divorced spouse outside the maximum with three children has
ordinary rates $300/$100/$100/$100. NH excess $600 leaves each auxiliary
$100; one child's own $30 deduction leaves it $70 and raises the other
children to $115 each. The divorced spouse remains $100. Earlier draft
code refunded the fixed beneficiaries' NH charges and incorrectly included
the divorced spouse's NH charge in the subject pool. These were arithmetic
integration errors, not alternative statutory readings.

Executed invariants in `test_track_b_gross_benefits_deductions.py` are:

- `test_no_deductions_is_exact_family_and_household_differential`: exact
  equality to ordinary G for both public forms, including Parisi families.
- `test_formula_bounds_monotonicity_households_order_and_determinism`:
  non-deductee rates do not fall when the first own-earnings deduction is
  added in the generated unreduced survivor families; rates do not exceed original benefits,
  subject totals do not exceed the maximum, separate-household temporary
  rates equal their prior rates, permanent rates equal GN 02603.050C,
  determinism and order independence. Hypothesis varies PIA, family size,
  partial amount and permanence.
- `test_unsupported_deductions_keep_named_denominator`: every named event
  refusal remains in the denominator and invalid IDs are input errors.
- `test_fields_remain_sealed_and_exact`: fractional partial payables remain
  exact and results cannot be constructed through their public class.
- `test_nh_partial_reservation_cannot_redistribute_original_rounding_slack`:
  a partial NH month does not release the preexisting unused dime-rounding
  balance. RS 02501.155B.3.c permits only the auxiliary's actual deduction
  to increase the other auxiliaries' partial benefits.

GN 02603.060 A.1 produces $182.80 for each child after E's full deduction;
A.2 caps E and C1 at $225.30; B.1 leaves E $37.20 and each child $170.40.
C.1 leaves separate-household C1 $137.10 while C2 and C3 receive $182.80.
C.2 keeps the zero dual C2 rate, pays C3 $225.30 and initially pays C1
$182.80; permanence raises C1 to $225.30. Existing A.5, A.8, A.9 and B.2
Parisi cases enter unchanged through the new path. A.6 and A.7 require
combined family maxima and remain refused by the declared lane scope.
Workers' compensation examples A.3, A.4 and B.3 remain refused.

RS 02501.130's no-care months pay the children $83.50 each.
RS 02501.160's full month pays same-household C2 $132 while E and C1 remain
at $99; June's partial C3 payment of $39 gives C2 $119. At permanence E
and C1 receive the same $132 or $119 rates. The captures' original
benefits round upward: PIA $213.10 has quoted OB $159.90 and PIA $242.30 has
quoted spouse OB $121.20. G's post-1982 dime flooring instead yields
$159.80 and $121.10. Equal OB weights make every stated adjusted payment
identical; tests pin both quoted OBs and modern OBs rather than overriding
the arithmetic or claiming historical rounding coverage. The captures do
not date these examples or establish why they used upward rounding.

### Readings taken and refusals kept

Reading taken (logged as `us:oasdi-ret-temporary-partial-deduction`):
GN 02603.050D.2 says "there are no partial deductions for temporary work
deductions". RS 02501.160 Example 2 nevertheless instructs immediate
same-household redistribution in June with C3 $39 and C2 $119, while E and
C1 remain $99 until permanence. This implementation follows the explicit
payment example and the dispatch's authorization of estimated partial
amounts. The literal GN sentence would refuse that temporary partial case;
it would withhold C2's $20 June increase. The source assertions pin both
sentences. No switch invents a different benefit amount.

Refusal kept (October 23, 2026), logged as
`us:oasdi-nh-charge-age-reduction-interaction`: the interaction of NH
reservations and age reductions is deferred coverage, not a conflict
between authoritative algorithms. GN 02603.050C lists both "work
deductions to be imposed against auxiliaries or survivors due to the
number holder's work" and the "Age reduction amount for all workers or
deductees" in PTAP, but no allocation procedure has been derived for the
combined configuration, and missing worked examples alone do not establish
an ambiguous reading. The implementation refuses the mixed configuration
as `deduction_age_work_interaction`; ordinary G/R2 age-reduced supported
inputs remain unchanged. No population processing, combined maximum determination,
multiple auxiliary-record selection or annual earnings determination is
in scope here.


## Operational saving clause, October 23, 2026

Verification class: statutory conformance on invented cases and captured
SSA rules. This extension admits no population, behavioral or forecast
claim. Max's d1338 selects SSA's operational interpretation of 203(a)(5)
(42 U.S.C. 403(a)(5)); d1802 authorizes its implementation here. This section
supersedes earlier descriptions of the default as a refusal.

### Declared interface and payment meaning

`SavingsClauseGuard(first_month, *, earlier_months_unknown,
reading=SavingsClauseReading.SSA_OPERATIONAL)` takes an exact `YearMonth`,
a built-in Boolean, and a canonical enum. Its read-only `reading` accessor
returns that enum. `LITERAL_REFUSAL` retains the G v2 behavior, and all
existing tests of that reading select it explicitly. `admit` returns a
sealed `FamilyBenefits`, including a protected result when needed;
`evaluate` returns that result in a sealed outcome. Validation happens once
at each public boundary; provenance and integrity checks do not claim
freshness or caller attribution.

`BeneficiaryBenefit.age_reduction_factor` retains the exact 402(q)
multiplier before money rounding (Fraction, zero through one).
`FamilyBenefits.worker_reduced_for_age` is a built-in Boolean derived from
the worker's declared reduction months; `worker_age_reduction_factor` stores
the exact Fraction multiplier and must agree with that flag. Rounded money cannot reconstruct
that factor or reliably identify an age reduction at very small amounts.
The established formula maximum, available room, proportional shares and
counted amounts do not change when the saving clause raises payment.
`age_adjusted_rate`, `auxiliary_payable`, and their exact and whole-dollar
totals contain the protected payment; the beneficiary note identifies it.
This implements RS 00630.400's statement: "The established FMAX will not
change—only total benefits payable are affected."

### Conditions and supported procedures

Under `SSA_OPERATIONAL`, the prior month must have two or more entitled
persons governed by the maximum, a binding maximum, and at least one
governed age-reduced beneficiary. The NH counts as a governed person.
A spouse whose own benefit began early is age-reduced too: 402(q)(3)(B)(i) and
(C)(i) take that benefit's reduction from the spouse's benefit (RS 00615.250).
`age_reduction_factor` is 1 when the spouse's own months are zero, so
`_reduced_for_age` compares the spouse's two rates. Both are whole dimes, and
the reduction is at least a dime, so they differ unless the share is zero. At
a zero share the governed total is an unreduced worker's PIA, which no PIA
increase lowers.
Divorced spouses and surviving divorced spouses outside the maximum are
absent from every operational predicate under Act 203(a)(3)(C): the person
count, membership, age trigger, age-factor comparison, deductions,
own-benefit checks and protected total. Their own ordinary rates remain
unchanged. `LITERAL_REFUSAL` retains its earlier predicates and behavior.
The next month's PIA must rise and its governed family total must fall.
These are the
four requirements in RS 00630.400's "1972 Family Payment Saving Clause".
Membership and exact worker/auxiliary age factors must be unchanged for the
supported payment computation. The four source conditions are evaluated
before this coverage boundary. A qualifying PIA increase and fall with
changed membership refuses as `savings_clause_membership_change` and retains
uncertain history. A membership-only decline without a PIA increase starts
no protection.
A simultaneous change of age factors or a declining formula maximum with
a qualifying overall fall refuses by name because the snapshots do not
isolate the PIA effect. For example, PIA/FMAX $100/$150 with an unreduced
worker, a spouse reduced 36 months and two children pays $145.60. PIA/FMAX
$101/$140 pays $136.70, but the PIA increase alone with FMAX $150 pays
$145.80. The simultaneous maximum decline is therefore not admitted as a
PIA-caused loss.
A later departure without a PIA increase starts no
protection. The guard carries an established protected total under RS
00615.801B.2, also retaining it while the ordinary formula payment overtakes
it because the source says it may become payable again. A change of
entitled identities, roles, worker entitlement or record kind during that
carried protection refuses, including later months after the change.

| Configuration | Result |
|---|---|
| Life case, only the worker reduced for age, stable auxiliaries | Subtract the new worker rate from the protected family payment, divide by the number of auxiliaries and round to equal dime rates (RS 00630.400) |
| Life case, one reduced spouse and at least one other auxiliary | Divide the family-payment loss by the auxiliary count; apply the spouse's exact RF to that increase and add it to the spouse's ordinary reduced rate; divide the remaining protected amount after the new worker and spouse rates among the other auxiliaries (RS 00630.400) |
| No qualifying age reduction, no PIA increase, or no immediate fall | No operational protection starts |
| Later raw payment is below an established protection | Reapply the captured procedure without changing formula FMAX (RS 00615.801B.2) |
| Entitlement membership changes at the first qualifying fall or during carried protection | `savings_clause_membership_change`; the captured 1972 procedure does not establish successor protection |
| Survivor, own-benefit offset, deduction, multiple reduced auxiliaries, lone reduced spouse, simultaneous age-factor change or declining FMAX with a qualifying fall, or a protected rate above OB | `savings_clause_rate_procedure`; the captured life-case allocation does not settle these rates |
| Prior history is unknown or a skipped month may hide protection ("Skipped months" below) | `savings_clause_history_unknown`, retained in every denominator |
| Explicit literal alternative reaches any later lower governed total | Existing `savings_clause_403a5` refusal; the original broad interpretation remains testable |

### Skipped months

A month whose formula G can't compute reaches the guard through `skip`,
directly or from `evaluate` or `household_month_outcome`. The guard gets its
PIA, if the caller gives one, but no total and no members. A month that G
computes and the guard then refuses goes through `admit`, which keeps its
total and members. Under `SSA_OPERATIONAL` a skipped month makes the history
unknown in three cases:

- **The month before can start a protection.** G computed it, the maximum
  reduced it, two or more governed persons were entitled, counting an
  entitled worker, one was reduced for age, and the skipped month's PIA is
  higher or not given. RS 00630.400's
  last condition, a lower total after the increase, stays open because the
  skipped month has no total. `_operational_can_start` holds these
  conditions for both `skip` and `admit`. `unknown_since` names the skipped
  month.
- **A total is already protected.** `unknown_since` names the skipped month.
- **The PIA rises, or may have risen, from the skipped month to the next.**
  The skipped month may itself have qualified. `unknown_since` names the
  skipped month, once the next month reaches the guard.

If an earlier month already made the history unknown, `unknown_since` keeps
that month. From then on, each month with a beneficiary subject to the
maximum refuses. In any other case a skipped month leaves the history as it
was. Before issue #682 the first case was missing, and G could pay later
months. `LITERAL_REFUSAL` already covered it: that reading protects a
qualifying month's total as soon as the PIA rises, so the second case
applies.

Invented example: a worker reduced for 60 months has a PIA of $2,040.00 and
a maximum of $3,598.70 in November 2026. He gets $1,428.00 and two children
get $779.30 each, $2,986.60 in all. In December the PIA rises to $2,080.80,
one child leaves, and G refuses the month because of a divorced wife's care
history. In January the formula gives the worker $1,456.50 and the other
child $1,040.40. G refuses January, because the guard can't tell whether
November's $2,986.60 is protected.

**Known over-refusal.** The guard can't see that a skipped month's total
didn't fall. So it refuses some families in which no protection could start,
in January and every later month with a beneficiary subject to the maximum.
Members can also change, or the total can stay equal, without a fall. Two
examples:

- **The members stay the same and the total rises.** If both children stay in
  the example, December's total would be $1,456.50 + 2 x $794.90 = $3,046.30.
- **The maximum equals the PIA.** The Act allows this for a disabled worker
  with a low AIME (403(a)(6)). The people under the maximum get $0, so the
  total is the worker's own benefit, which rises with the PIA while he stays
  entitled. Invented example: AIME $800, a 2024 PIA of $720 and a spouse
  reduced for 36 months. November 2026 pays $734.40 and $0. December's PIA is
  $749.00, and G refuses the month for another reason.

**A refused month that is now paid.** A later month with nobody under the
maximum can now be paid where it was refused as
`savings_clause_membership_change`, because the history became unknown before
that change was seen. Such a month pays only the worker's own benefit and
any divorced beneficiary's, which the maximum does not reduce. In the first
example, let both children stay, refuse December 2026 for another reason, and
let one child leave in December 2027 and the other in February 2028. A guard
that sees every month refuses February 2028 for the membership change. G now
pays the worker $1,485.60.

**Not covered.** `_savings_payment` can refuse a month under a protected
total, for example when the protected rate passes the original benefit. The
guard keeps the protected total but doesn't know what that month paid. If
the PIA then rises, it doesn't mark the history unknown. Invented example: a
worker reduced for 60 months and two children have PIA and maximum
$1,000/$1,500, $1,010/$1,500, $1/$1 and $1,010/$1,500. G refuses the third
month and pays the fourth $1,200.00. The third month's equal dime rates
would have totaled $1,200.10. They exceed the children's original benefits,
so this shows the path and not a lawful amount (issue #688).

`tests/test_track_b_gross_benefits_savings_skipped_month.py` works these
rules out from November's declared facts. Its Hypothesis property
`test_no_month_is_paid_after_a_refused_month_that_may_hide_a_protection`
checks both directions: a refused month that may hide a protection leaves no
later month with a beneficiary subject to the maximum paid, and with no
possible protection and no later PIA increase the formula payment stands.

### Invented worked calculations and source integrity

The capture contains a procedure, not worked dollar figures. These invented
calculations therefore make no claim that their figures are quoted SSA
examples. `test_operational_source_rules_are_quoted_from_captures` checks
every cited rule verbatim against the existing SHA-pinned RS 00630.400 and
RS 00615.801 captures; the original manifest test recomputes their SHA-256.

1. Only worker reduced: PIA $1,000, FMAX $1,500, worker reduced 60 months
   to $700, two children $250 each: $1,200 total. PIA rises to $1,010,
   FMAX unchanged, worker $707 and children $245: $1,197. Protection pays
   each child ($1,200 − $707)/2 = $246.50, restoring $1,200 exact and
   $1,199 after separate whole-dollar floors. Formula FMAX stays $1,500.
2. Worker and spouse reduced: the same initial worker and FMAX, spouse
   and two children receive $108.20, $166.60, $166.60: $1,141.40 total.
   PIA $1,010 yields worker $707, spouse $106.10, children $163.30 each:
   $1,139.70. Loss $1.70 divided by three rounds up to $0.60; the
   spouse's 65 percent factor gives $0.39, floored to $0.30. Spouse
   $106.40 leaves ($1,141.40 − $707 − $106.40)/2 = $164 per child.
   Exact and whole-dollar totals are $1,141.40 and $1,141.
3. Rounding boundary: first case with PIA rising to $1,001 gives worker
   $700.70. Equal protected children need $249.65 each; $249.70 each
   pays $1,200.10. Rounding each down to $249.60 instead pays $1,199.90.
   This ten-cent shortfall is the explicit reading question below.
4. The actual round-11 COLA witness is retained: survivor PIA $4.40,
   formula maximum $6.60, two unreduced widows $2.40 each and a
   mother/father $1.80, total $6.60. A 2.3 percent COLA yields PIA
   $4.50, maximum $6.70, and shares $2.40, $2.40, $1.70: $6.50.
   The operational age condition fails, so no protection starts; the
   explicit literal reading refuses. There is no assertion that a COLA
   alone cannot lower payment.

### Executed invariants

- Each reading starts on exactly its own declared conditions:
  `test_both_readings_start_exactly_on_their_conditions` (Hypothesis).
- Protected supported payment is at least the protected total; equal-dime
  rounding excess is strictly less than the number of remaining auxiliaries
  times one dime. Formula FMAX and counted subject total remain unchanged:
  the same property and the worker/spouse/rounding example tests. The
  deterministic property also checks every protected rate against OB; the
  carry property refuses a later lower PIA when its protected rate would
  exceed OB (203(a)(4); the capture does not settle above-OB payment).
- Allocation and protection are deterministic and independent of beneficiary
  order: `test_operational_is_deterministic_order_independent_and_sealed`
  (Hypothesis).
- Carried protection can become payable again:
  `test_operational_carries_and_can_become_payable_again` and Hypothesis
  `test_operational_carry_membership_refusal_and_denominator_properties`.
- Every named operational refusal preserves the full row and weight:
  `test_operational_named_refusals_stay_in_denominator` and the preceding
  Hypothesis carry/membership/denominator property.
- Membership-driven declines without PIA increases start no protection:
  `test_operational_child_departure_never_starts_without_pia_increase` and
  Hypothesis `test_membership_declines_without_pia_increases_never_start_protection`.
- Concurrent changes of exact worker or auxiliary age factors cannot be
  silently attributed to a PIA increase or silently treated as unprotected:
  Hypothesis `test_simultaneous_basis_change_refuses_ambiguous_fall`
  keeps each qualifying mixed-change fall as a named refusal. An improving
  worker factor is included: PIA $100/RF60 gives $120; PIA $102/RF59
  gives $119.80, even though changing RF alone raises payment to $120.40.
- Invalid enum values and forged protected outputs are input errors:
  `test_default_is_operational_and_literal_is_explicit` and
  `test_operational_worker_reduction_protects_payment_not_maximum`.
- The literal alternative retains the original paths and denominator rules
  in the pre-existing guard property suite, now explicitly selected.

### Reading taken: the direction of the operational rounding

This is the session's reading under Max's 2026-10-20 delegation, logged in
the source-conflict rulings as
`us:oasdi-saving-clause-operational-rate-rounding` (P1: the Act's "assure
... will not be less" fixes the direction the procedure leaves open).
The captured rate procedure says "Difference ÷ By the Number of Auxiliaries
(rounded) = Auxiliary Rate;" and "Difference ÷ the Number of Auxiliaries
Rounded = Increase." It does not state the direction. Act 203(a)(5) says
"smallest amount that would have been required in order to assure that
the total of monthly benefits payable on the basis of such wages and
self-employment income for any such subsequent month will not be less";
ordinary modern rates under RS 00615.201 round down. The implementation
uses the smallest equal dime rates that meet the protected total (round
up), while still flooring the spouse's age-reduced increase. The boundary
above changes total payment by $0.20 versus flooring equal child rates,
and prevents a $0.10 shortfall. `LITERAL_REFUSAL` is the conservative
alternative when a protected raise would be required. No rounding choice
is hidden; the example and mutation check pin it. A carried protection that
would require an auxiliary rate above OB refuses with
`savings_clause_rate_procedure`: 203(a)(4) describes decreases, while the
captured .400 procedure does not state its OB cap. The minimized executed
case has PIA/maximum $0.40/$0.60, then $0.50/$0.60, then $0.10/$0.10,
a worker reduced 60 months and two children. Before this check the final
children would each receive $0.20 despite dime-rounded OB $0; that is now
an explicit refusal, not an admitted above-OB interpretation.

RS 00615.801B.2 says "until the table or formula maximum becomes larger"
and immediately adds that "it is possible that the savings clause maximum
may again become payable". The guard retains its protected history through
an intervening larger ordinary payment and refuses membership changes
while that history is carried. This deliberately conservative membership
boundary may refuse a change during an otherwise dormant protection.
The invented case in
`test_operational_carry_membership_refusal_and_denominator_properties`
starts at PIA $1,000, maximum $1,500, a worker reduced for 60 months and
two children: January pays $1,200. February PIA $1,001 establishes the
$1,200 protected floor and pays $1,200.10 after rounding. March's maximum
$1,600 allows the ordinary $1,299.70, while the $1,200 floor and its
January origin remain recorded. Removing one child in April would allow
an ordinary $1,201.20, above that floor, but the dormant-history membership
boundary refuses it. Extinguishing the history in March would instead
admit that $1,201.20. The existing Hypothesis property executes this
boundary and preserves the refused row and weight in the denominator;
the source-quote test pins the complete "may again become payable" rule.

### Deduction history and protected payment totals

The saving-clause guard must inspect deduction metadata in both the current
and prior month. Deduction results retain a deductee's pre-offset
`age_adjusted_rate` while changing `auxiliary_payable` and other members'
maximum shares. Those rates therefore cannot establish an operational
family payment without an additional captured rule. Numeric `deduction`
and `reserved_work_deduction` count even when `deduction_reason` is absent
for an NH-only reservation. These fields remain part of each sealed result.
Subject own-benefit facts are likewise checked in both months before
establishing or extending protection, even while a carried floor is dormant.
An own benefit ceasing at the trigger cannot turn the prior pre-offset
diagnostic total into a payment floor. These unsettled procedures refuse
as `savings_clause_rate_procedure` and retain the uncertain history.

Executed counterexample: January PIA $1,000, FMAX $1,500, a worker reduced
60 months to $700, and two children. One child's full permanent own-work
deduction leaves the other child $500; actual record payment is $1,200.
The deductee retains a diagnostic $250 age rate, making the pre-offset
saving-clause total $1,450. With PIA $1,010 and no deduction in February,
ordinary payment is $1,197. A guard looking only at February's deduction
flags formerly raised that payment to the spurious $1,450 floor. Candidate
protections now refuse as `savings_clause_rate_procedure` if either month
has a subject deduction. An already carried protection also refuses that
interaction even when the diagnostic pre-offset total is above its floor.
The uncertain history is retained for later months. A month with no active
or candidate protection still returns its genuine result unchanged.

The existing Hypothesis
`test_operational_carry_membership_refusal_and_denominator_properties`
executes both historical and current-deduction controls, including this
$1,000 example. The gap belongs to RS 00630.400's uncaptured interaction
with GN 02603.050, not to input validity. No protected amount is inferred
from a diagnostic pre-offset total, and every refusal retains its row and
weight. Completing this combined payment procedure remains outside scope.

### Refused: gaps in the operational procedure (sources silent)

Refusals kept (October 23, 2026), logged as
`us:oasdi-saving-clause-procedure-gaps`. Ruling d1338 chose RS 00630.400's
operational procedure over the Act's literal "any such subsequent month",
and that procedure states only the life-case allocation with the worker
alone, or one spouse and other auxiliaries, reduced for age. It says
nothing on how a protection survives a change of entitled membership
(`savings_clause_membership_change`), nor on survivor, own-benefit,
deduction, multiple-reduced, lone-reduced-spouse, mixed-basis or above-OB
rates (`savings_clause_rate_procedure`). Falling back to the literal Act
would reverse d1338 for those months, and no other captured SSA source
supplies the allocation, so each stays refused and counted.

### Round-2 input and history regressions

The following are invented calculations, not published SSA examples.

| Inputs | Ordinary calculation and resulting boundary |
|---|---|
| January 2024 PIA $4/MAX $6, spouse reduced 60 months | Spouse $1.30, whole dollars $1; a no-care declaration is invalid and cannot replace this with $0 |
| Same record, plus two children and a full spouse own-work deduction | Children $1 each, whole dollars $1 each; a child event payable $.60 withholds zero and is invalid |
| PIA $48/MAX $78, spouse reduced 60 months and three children | A full spouse deduction leaves children $10 each; adding a child's zero-withholding $7.50 marker is invalid |
| Survivor PIA $1/MAX $1.10, three children | $.30 each and $.90 total; a $.30 own-work marker is invalid and cannot raise siblings to $.40 |
| PIA $.40/MAX $.60 rises to $.50 with unchanged MAX and worker RF60; children C0/C1 become C0/C2 | Ordinary totals $.40 then $.30; the qualifying membership change refuses, whereas stable membership protects $.50 |
| PIA $1,000/MAX $1,500 rises to $1,010, worker RF60 | January $1,200; replacement/removal gives ordinary $1,197 and addition $1,196.90; all qualifying membership changes refuse |
| Spouse or child own benefit $.10 ceases as PIA $1 rises to $1.10, MAX $1.50, worker RF60 | Prior actual total $1.20, pre-offset diagnostic $1.30; current ordinary $1.10 cannot establish a $1.30 floor and refuses |

The new files `test_track_b_gross_benefits_deductions_fix_round_2.py` and
`test_track_b_gross_benefits_savings_fix_round_2.py` execute these boundaries.
Every new invariant has a Hypothesis property beside the examples:

- `test_under_fra_attestation_cannot_admit_an_age_reduced_spouse` and
  `test_no_care_spouse_requires_unreduced_under_fra_attestation` enforce
  the spouse age exclusion and required eligibility fact in both public
  forms. `test_age_reduced_no_care_is_input_error_before_refusal` keeps
  invalid declarations out of the denominator even with a held refusal.
  `test_supplied_younger_cohort_needs_no_age_attestation` checks exact
  equality with the explicitly attested result using either cohort field.
  `test_supplied_older_cohort_is_input_error_before_household_refusal`
  checks input priority and zero denominator rows.
  `test_cohort_fra_interval_uses_attestation_only_when_needed` pins both
  interval endpoints across generated cohorts 1938–1960 against an
  independent Act 216(l) FRA schedule, retaining explicit cohort 1958
  examples. `test_each_household_entitlement_checks_no_care_age_before_refusal`
  generates positive reductions and pins repeated-person order independence.
  `test_supplied_delayed_credits_exclude_no_care_even_inside_cohort_interval`
  generates positive credits and checks that attestation cannot override
  a supplied post-FRA fact.
- `test_zero_event_cannot_change_existing_full_deduction_output` rejects
  permanent and temporary no-op events without any result or denominator
  change, preserving exact and whole-dollar controls, determinism and the
  existing full age-reduced deductee. R2's Hypothesis property
  `test_r2_emits_only_positive_actual_deduction_events` differentially
  checks every emitted final/provisional G event against actual deductions.
- `test_qualifying_membership_change_is_order_independent_refusal` keeps
  first-trigger membership changes in the weighted denominator and retains
  uncertain history independently of beneficiary order.
  `test_membership_decline_without_pia_increase_stays_admitted` preserves
  the supported no-PIA-increase control.
- `test_prior_own_benefit_cessation_always_preserves_uncertain_history`
  and `test_current_own_benefit_never_certifies_candidate_or_carried_protection`
  prohibit a diagnostic pre-offset own-benefit rate from establishing or
  extending protection, including dormant protection. Every legal refusal
  retains its full weight; input errors retain no denominator row.

These implement the orchestrator's settled readings under Max's
2026-10-20 delegation. First-trigger membership and prior-month own-benefit
cessation add deferred procedure coverage, with the named reasons above;
they do not assert an alternative supported payment algorithm. The existing
temporary-partial reading, least-sufficient-dime rounding, qualified
monotonicity, A.1 exception and deduction-history refusal remain in force.

### Not in scope

No combined family maximum, multiple auxiliary records, survivor allocation
extension, unknown-history reconstruction, population application or
empirical claim is added by this saving-clause implementation.

GN 02603.050A.1 expressly excepts a single full permanent deduction with
no other deduction: "disregard that beneficiary when distributing the
family maximum". Accordingly the implementation reserves no age reduction
for that one row. The invented regression
`test_single_full_permanent_exception_disregards_age_reduction` uses a
$400 PIA, $650 maximum and age-reduced spouse with two children. The children
receive $125 each. Blind application of C's age-reserve formula would retain
$20.90 and pay $114.50 each. This is an intended exception to the general
permanent-formula identity, rather than an alternate default interpretation.
The requested absolute non-deductee monotonicity invariant cannot hold
together with A.1 and C. A.1 says "and no other deduction is involved for
any beneficiary"; C includes "Age reduction amount for all workers or
deductees". Thus adding a second deductee ends the exception and restores
the first deductee's age reserve. The same test pins and property-tests
this intended discontinuity over integer scales 1 through 20. The
minimized invented case has PIA $48, maximum $78, a spouse reduced for 60
months and three children. Baseline child rates are $7.50 and the spouse's
age reserve is $2.70. A full permanent spouse deduction pays the children
$10 each. Adding a child's $0.10 own deduction leaves that child $7.40
and gives each other child floor(($30 − $2.70 − $7.40) / 2) = $9.90.
Extending the disregard despite the second deductee would instead pay
$11.30 each, but contradicts A.1's explicit no-other-deduction condition.
The $48 case was minimized on the original maximum/PIA ratio of 13/8,
with dime-aligned amounts and a $0.10 additional deduction, after reducing
the child count from five to three. This is a qualified invariant, not a
silently changed payment rule.
`test_all_dual_beneficiaries_do_not_gain_from_another_deduction` preserves
GN 02603.045's exclusion of dually entitled recipients from increases.

`test_impossible_payable_precedes_statutory_refusal` property-tests the
input-before-coverage invariant in both new public forms: a payable plus
number-holder reservation above the original benefit is invalid even when
the record carries an otherwise refused workers' compensation offset. Such
an input creates no denominator row. Exact post-reduction bounds are checked
when the ordinary G computation admits that configuration.

GN 02603.060 A.2's narrative says "That is $548.40 divided by 2
individuals = 225.30." Its displayed formula correctly gives $274.20
before the original-benefit cap of $225.30. The existing A.2 test pins the
literal narrative, raw quotient and capped payment side by side. This is
an omitted cap in the narrative, not an alternate arithmetic rule.


## Readings pass, October 23, 2026

Verification class: statutory conformance on invented cases and captured
sources; no population claim. Under Max's 2026-10-20 delegation, single
readings are the session's call under his principles (P1 statute first,
P2 regulations are law, P3 the agency breaks true ties, P4 taxpayer
choices), logged in the source-conflict rulings with the ids below;
patterns and collisions between principles go to him. Ruling d1418 had
kept the older readings as defaults pending a population need; this pass
decides each one. Every money-changing reading keeps the rejected
alternatives pinned as diagnostics, and every remaining refusal keeps its
row and weight in the denominators.

| Item | Id | Outcome | Basis |
|---|---|---|---|
| 403(a)(5) literal or operational | `us:oasdi-family-maximum-saving-clause` | Operational default, literal behind a switch | Max, d1338 |
| Operational rounding direction | `us:oasdi-saving-clause-operational-rate-rounding` | Round equal rates up | P1 |
| Gaps in the operational procedure | `us:oasdi-saving-clause-procedure-gaps` | Refused | Sources silent |
| Zero reached only after auxiliary age reduction | `us:oasdi-dual-entitlement-zero-after-age-reduction` | Keep the age reduction in PTAP, redistribute only the dual-entitlement amount: children $114.50 each, was refused | 20 CFR 404.403(a)(5), 404.407(a); GN .060 B.2; P3 |
| Circular parent count | `us:oasdi-parent-entitlement-count-interval` | The set satisfying 402(h)(1)(D) for both parents, at the unrounded percentages: other parent $825, was refused; two parents in the band stay refused | P1 |
| DWB from January 1984, pre-1978-capable cohorts | `us:oasdi-dwb-1984-pre-1978-history` | Under 60: .715 of the unreduced WIB ($715, was refused); from 60: refused, unless the declared months settle it | Specific over general |
| Historical dual entitlement | `us:oasdi-dual-entitlement-pre-1978-history` | Refused | Sources silent |
| Exact fractions or float reuse | `us:oasdi-reduction-exact-fractions` | Exact fractions | Not a conflict (Act and RS 00615.005B agree) |
| Disability-maximum rounding | `us:oasdi-disability-family-maximum-rounding` | Floor to the dime (contrary blind view recorded) | P1's gap-filling clause; the agency's published reading |
| Temporary partial deduction | `us:oasdi-ret-temporary-partial-deduction` | Follow the RS 02501.160 example in G | Specific over general; P3 |
| NH reservations with age reductions | `us:oasdi-nh-charge-age-reduction-interaction` | Refused | Deferred coverage, not a conflict |

This pass added the statutory texts it newly relies on (42 U.S.C.
402(d)(1)(D), (d)(5), (e)(1), (h)(1)(D), (h)(2), (k)(3)(A), (k)(4) and
(s)) to `lii_usc_402_415_excerpts.txt`, from a re-fetch whose LII body
matched the pinned 402 SHA-256 byte for byte.
`tests/test_track_b_readings_20261023.py` checks the bookkeeping:

- It requires the `# Source conflict <id>` markers in `gross_benefits.py`,
  `ret_ledger.py`, `ret_grace.py` and `arf.py` to match its list of
  readings. It allows no marker in `recompute.py` or `ret_params.py`. In
  all six, it allows a reading's id and the words "source conflict" only
  inside a marker.
- It requires this note and the R2 and R3 notes to name their own readings.
  It allows the words "Needs Max's judgment" only in the passages it lists,
  all in this note, so any other use of them fails until someone lists it.
- It looks for ten statutory excerpts in the capture, after `source_text`
  normalizes whitespace and apostrophes.

The invented conformance lattice stays the same; only the
`parent_benefit` witness moved to two parents in the band.

## Round-3 input premises and excluded beneficiaries

Verification class: statutory conformance on invented cases and captured
rules. This round adds no population, behavioral or forecast claim.

The own-work input bound applies before either family or household
coverage refusal only when the original-benefit bound is settled.
`OWN_EARNINGS_TEST` requires payable plus NH reservation strictly below
that upper bound: equality leaves no room for a positive own deduction. GN 02603.050A says "In all cases,
beneficiaries are still limited to the original benefit amount." The
deduction entry points take `RecordState` before a `SavingsClauseGuard`,
but can receive an administrative-finality condition. RS 00615.754A.3
protects rates established using another PIA and maximum; those rates can
exceed the OB from the correct declared PIA. The round-5 fact table in the
RET design note therefore suppresses this early bound when record finality
or the affected beneficiary's protection unsettles F4. G then retains the
original named coverage refusal. The source-conflict identifier is
`us:oasdi-finality-protected-rates-before-coverage`.

The bound uses a widow's supplied larger OB basis and a parent's
conservative one-parent OB (Act 202(e)/(f)(2), 202(h)(2)). On PIA $4, a
parent's OB is $3.30 and a payable $3 event legitimately withholds $.30;
using the two-parent $3 rate as an unconditional upper bound would reject
that valid case. A widow with OB basis $5 and payable $4 likewise withholds
$1. Equality remains permitted for dual-entitlement markers and other
event reasons according to their existing semantics.

The fact-pattern input errors added in this PR's third and fourth fix
rounds have these premises. RET uses the same table in its design note.

| Fact pattern classified as `InvalidFamilyInput` | Source proving impossibility | What would falsify the premise |
|---|---|---|
| RET NH or auxiliary FRA declaration lies outside every possible attainment month in the supplied G cohort | Act 203(f)(8)(E), (9); 20 CFR 404.430(b), 404.434(c); RS 02501.021B.3; cohort/attainment conventions in RS 00615.003/.010 | A birthday within the cohort whose RIB FRA satisfies the declaration; every such intersecting declaration remains admitted |
| An auxiliary and that same person's own benefit supply different SSA birth cohorts, even if their FRA declaration fits both separately | Act 202(q)(6); RS 00615.003/.010; G's existing single-person cohort-consistency contract | The fields describe different people or different declared cohort conventions; this interface permits neither |
| RET declaration places FRA after a supplied own DRC-increased G snapshot | Act 202(w)(2); RS 00615.692 | Credits belonging only to the deceased NH, or an own age reduction without own delayed credits; neither proves the survivor's age |
| Own-work payable plus NH reservation equals the applicable settled OB upper bound | GN 02603.050A's OB limit and a strictly positive own-work deduction | Administrative finality can protect a rate based on another PIA; the early bound is skipped for that affected scope. Larger widow OBs and one-parent rates remain preserved |
| G and RET declare opposite NH entitlement for the same person and month | Act 202(a), 203(b); `WORKER_NOT_ENTITLED` explicitly declares no RIB/DIB entitlement, while RET `entitled_months` declares entitlement; G's record kind also determines whether an NH benefit exists | Different people or months, or a declaration about cash rather than entitlement; this interface distinguishes zero cash from absence of entitlement |
| A person's known SSA cohort differs between monthly contexts, including between an explicit cohort and an own-benefit cohort | Act 202(q)(6); RS 00615.003/.010 define one birth cohort for one person; G already requires the same identity across household records | Different people or cohort conventions; neither is allowed for one identifier. Missing cohort facts do not imply a conflicting cohort |
| RET declares an entitled spouse whose declared own RIB/DIB PIA equals or exceeds half the insured person's PIA, with F5 settled | Act 202(b)(1)(D), (c)(1)(D); RS 00202.005; G's canonical spouse entitlement predicate compares the declared PIAs directly | No own entitlement in that month, a different person's own PIA, or administrative finality protecting a rate based on another PIA |
| An entitled NH's RET original rate differs from G's declared PIA, or a DIB NH's gross rate differs from that PIA, with F1/F2 settled | RS 02501.110 states the NH original benefit is 100% of PIA; Social Security Bulletin 75(3), Table 2 shows DIB worker benefit at 100% of PIA; the G/RET interface copies these declared rates directly | An unentitled month, a different person/month, or an unsettler in the round-5 fact table: finality, prior reduced RIB or WC offset as applicable |

### Reproduced cases and invariants

With survivor PIA $4/MAX $6 and child OB $3, own-work payable $3, or NH
reservation $1 plus payable $2, is invalid with another-record entitlement
or another condition that leaves F4 settled. With administrative finality,
the ordinary-PIA bound is unsettled and the named refusal retains its row
and weight. PIA/MAX/OB $0 with payable $0 is also
invalid when F4 is settled; protected-rate conditions retain their named
refusal. Both public forms produce no outcome or denominator row. The
test `test_own_event_at_ob_cap_errors_before_coverage_and_has_no_row`
pins actual and estimated events; Hypothesis
`test_upper_bound_equality_is_invalid_for_every_exact_reservation` varies
PIA, role, exact reservation, coverage condition and public form.
`test_other_event_equality_keeps_existing_named_refusal` and
`test_dual_marker_at_original_benefit_stays_supported` preserve the other
event semantics and counted coverage refusals. The parent and larger-widow
tests pin the valid routes described above.

In the excluded-divorced-spouse regression, January 2026 retirement PIA
$4/MAX $6 rises to PIA $4.10 with MAX unchanged in February. The unreduced
worker and two children have no governed age reduction. Adding an
age-reduced divorced spouse D does not start protection: the children
receive $.90 each and D receives $1.30. Exact record payment is $7.20,
the sum of separate whole-dollar payments is $5, and protected total is
`None`. At PIA $.40 to $.50/MAX $.60 the children receive $0 each,
D $.10, exact record $.60 and whole-dollar record $0. Both beneficiary
orders are pinned in
`test_review_outside_divorced_age_reduction_cannot_start_protection`.
The surviving-divorced regression uses the independently retained
survivor COLA fall from governed $6.60 to $6.50; that person's age reduction
cannot start protection for the governed survivors.

Hypothesis histories in
`test_property_operational_histories_treat_outside_people_as_absent` enforce
unchanged other-person rates, protected totals, history and refusal
decisions when either excluded spouse role is added or removed, in both
orders. Named examples also cover active and dormant protection,
excluded age-factor changes, and a sole governed survivor whose second
person is outside the maximum. Every excluded person's own row remains
ordinary. The old-guard comparison retains all 480 `LITERAL_REFUSAL` rows.

No new statutory reading is required. The existing operational/literal
choice and all previously recorded readings remain unchanged. No source
capture, registry input or source manifest changes in this round.

## PR 563 round 4: outside deductions and competing exceptions

Verification class: statutory conformance on invented cases and captured
rules only. This round admits no population, behavioral or forecast claim.

### Subject events and the deduction pipeline

Act 203(a)(3)(C) computes the governed family as if the divorced or
surviving divorced spouse were absent. GN 02603.020B states:

> When any auxiliary or survivor is entitled to benefits that are not subject to the family maximum; i.e., a divorced spouse or surviving divorced spouse, consider only the auxiliaries or survivors who are subject to the maximum in calculating a benefit readjustment.

The GN 02603.050A.1 sole-deductee predicate therefore counts subject events.
An outside event still reduces that person's own cash. With January 2024
retirement PIA $400 and MAX $600, spouse B has cohort 1960 and 36 reduction
months, C is a child, and outside spouse D has cohort 1962 and 60 reduction
months with no current or first-entitlement child in care. Full permanent
own-work deductions on B and D leave NH $400, B $0, C $200 and D $0:
record payment $600. The former $175 child rate and $575 total incorrectly
counted D's event. At PIA $.80/MAX $1.20, C receives $.40 instead of $.30.
Both public forms and beneficiary orders execute these cases.

The survivor counterpart has PIA $400/MAX $600, widow B with cohort 1960,
36 reduction months and an 80-month reduction period, and three children.
Adding a surviving divorced spouse with cohort 1962, 60 reduction months,
an 84-month period and a full own-work deduction preserves each child's
$200 payment. The former event count reduced each child to $192.10.

The audit covered every deduction-pipeline event use: removal of explicit
dual markers, the empty-event shortcut, deferred age/NH allocation
coverage, the subject explicit/permanent sets, the sole-full predicate,
per-row cash updates, and subject reservations in the readjustment loop.
Subject sets govern readjustment and its age/NH coverage check. Validation
and unsupported event reasons still apply to every declared beneficiary;
a malformed outside declaration or an outside person's own uncovered
procedure can invalidate or refuse the complete public call.

The empty-event shortcut also required correction: NH reservations must
be applied even when there is no own-work event. With PIA $400/MAX $600,
two children ordinarily receive $100 each. A $10 NH reservation on one
child leaves that child $90, whether D and D's own event are present or
absent. The earlier shortcut paid $100 until D's event activated the
allocation loop. Outside ages and outside NH reservations likewise cannot
supply a subject age/NH coverage trigger (GN 02603.020B; RS 02501.155B.3.c).

### Readings for the orchestrator: A.1 and A.2 composition

The conflict is named
`us:oasdi-sole-full-deduction-zero-dual-composition`. GN 02603.050A.1 says:

> If a beneficiary is subject to a full permanent deduction for any reason and no other deduction is involved for any beneficiary, disregard that beneficiary when distributing the family maximum.

GN 02603.040A lists "Deduction because of entitlement to a benefit on
another record" first in its deduction priority. This supports counting
zero-rate dual entitlement as another deduction that blocks A.1.
GN 02603.050A.2 instead says:

> If dual entitlement reduces a beneficiary's rate to $0.00 (technically entitled) regardless of other deductions that may apply for any other beneficiary on record disregard the dually entitled beneficiary when distributing the family maximum.

Disregarding that row first can leave the full permanent deductee alone.
The captures do not settle the composition. The orchestrator's round-4
ruling adopts neither payment when they differ. G raises
`sole_full_deduction_zero_dual_composition`, retaining the refusal and its
weight in every denominator. The check compares subject payments under
both compositions using the same statutory allocation procedure. It runs
when one subject full permanent deduction would qualify after disregarding
zero dual rows, at least one such row exists, and no positive dual rate or
NH reservation independently blocks A.1. Equal-payment cases compute,
including an unbound maximum or no age amount to reserve. Partial,
temporary and multiple subject events retain their existing procedure.

For PIA $400/MAX $600, spouse B with 36 reduction months, child C and
technically entitled child Z with own DIB $400, B's full permanent
deduction produces C $175/record $575 under strict A.1, versus
C $200/record $600 when A.2 is applied first. The $.80/$1.20 case differs
by $.10. These are invented calculations derived from captured rules;
no new published monetary example or capture is introduced.

The check precedes any result admitted to a saving-clause guard.
Round 3's `_savings_membership` continues to omit outside beneficiaries.
Zero dual rows remain declared subject members; comparing the deduction
compositions does not rewrite membership or the order of NH and own-work
charges. The ordinary deduction priority and the earlier saving-clause
readings remain in effect.

### Executed invariants

| Invariant | Executing test |
| --- | --- |
| Adding a supported outside spouse, with or without an event, preserves every subject payment in any order | `test_review_outside_deduction_cannot_lower_governed_child`; `test_surviving_divorced_deduction_cannot_lower_governed_children`; Hypothesis `test_outside_independence_in_any_beneficiary_order` |
| NH reservations apply independently of an outside event or age | `test_outside_only_event_cannot_activate_subject_nh_deduction`; `test_outside_age_and_nh_reservation_do_not_trigger_subject_coverage`; Hypothesis `test_outside_independence_with_nh_only_reservations` |
| The composition refusal occurs exactly when the two readings give different subject payments | `test_review_zero_dual_composition_refuses_with_preserved_denominator`; Hypothesis `test_composition_refusal_exactly_matches_competing_payment_readings` |
| Equal-payment compositions and independent blockers retain computation | `test_composition_valid_controls_keep_computing` |
| A difference only in counted maximum room cannot trigger a payment-conflict refusal | `test_composition_agrees_when_only_counted_reservation_changes` |
| New reason metadata, exception notes and the complete refusal denominator retain their integrity | `test_zero_dual_composition_refusal_notes_preserve_reason_and_weight`; `test_every_unsupported_reason_has_a_refusal_case`; `test_every_retained_refusal_has_an_executed_named_witness` |

Only named Track B test modules are run locally. Tier-policy and
birth-evidence checks remain with CI. The conformance report is regenerated
after the final rule, witness and report-input edits.


## PR 563 round 5: protected rates and early deduction bounds

Verification class remains statutory conformance on invented declarations
and captured rules. No population, behavioral or forecast claim is added.

The ordinary OB bound in `_check_deduction_amount_bounds` now uses G's
shared `_PREFLIGHT_FACT_UNSETTLERS` table and `_fact_is_settled` predicate,
with a separate request for a conservative upper bound rather than an
exact original rate.
The full fact and refusal table, source quotations and input-error audit
are in the RET design note's round-5 section. Administrative finality can
protect a rate based on a different PIA and maximum (RS 00615.754A.3).
Accordingly an amount exceeding, or an own-work amount equal to, the OB
from the correct PIA is not necessarily impossible. The early bound skips
that affected scope and G retains its named coverage refusal, outcome row
and full declared weight. Protection on one auxiliary does not exempt an
unprotected auxiliary from the bound.

Deferred reason labels retain their actual role, record-kind and date
scope. A parent reason does not change a child's OB, and widow DRC
protection applies to survivors (RS 00615.712). An unresolved parent count
leaves the exact rate uncertain between 75% and 82.5%, while the one-parent
82.5% upper bound remains usable (RS 00209.001/.015). Both direct and
household paths reject a reservation or payable above that bound unless
a separate rate protection unsettles it.

Historical gross and exact OB require different inferences. Before January
1973, the modern widow OB is unsettled: RS 00615.005A.2/.5 records the
change from 82.5% to 100% of PIA. After that date the exact ordinary OB
remains checked. But RS 00615.010 gives a sole surviving widow(er)
"$84.50 reduced for months of entitlement" or the higher ordinary WIB,
and says the sole-survivor rate was eliminated when the NH "died after
1981 and was not eligible for RIB or DIB". Ordinary OB therefore does not
establish a gross upper bound on a declared historical path. Old payment,
eligibility or first-DIB metadata, or an expressly deferred historical
eligibility or pre-1980 DIB refusal, keep that bound unsettled, including in
a later payment month. The original coverage refusal remains. This is conservative
handling of declared historical paths, not a complete adjudication of
RS 00615.650; no minimum or protected payment formula is added. Undated
current-domain snapshots retain their existing admitted scope.

For nonwidow auxiliaries in actual pre-1983 payment months, the captures
do not establish that the modern dime-floored OB is unchanged across the
historical rounding rules. Their F4 comparison therefore remains unsettled.
Modern payment dates keep that comparison, even with an older maximum
eligibility refusal.

This changes the inference from a potentially wrong OB basis. It preserves
the strict own-work requirement against actual computed gross, the
canonical one-parent upper bound, larger widow OBs, all positive-withholding
money rules and every post-G amount check. The direct and household paths
are pinned by
`test_protected_deduction_rate_is_not_bounded_by_correct_pia_ob` in
`tests/test_track_b_ret_ledger_fix_round_5.py`. The source conflict is
`us:oasdi-finality-protected-rates-before-coverage`, following the delegated
ruling. No protected cash payment is newly implemented.
