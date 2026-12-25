"""Run one registered post hoc comparison and write its checked report."""

# ruff: noqa: E402

import argparse
import contextlib
import io
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for location in (ROOT / "src", ROOT / "scripts"):
    if str(location) not in sys.path:
        sys.path.insert(0, str(location))

from populace_dynamics.group_breakdowns import (
    common,
    compared_tables,
)
from populace_dynamics.group_breakdowns import compared_run as cr

SUFFIX = "_compared_groups_posthoc_v1.json"


def _binding(settings, parent, state, digest, sidecar):
    if state.registration_pointer == parent["registration_pointer"]:
        raise common.GroupBreakdownRefusal("new registration required")
    common.assert_exact_cells(settings["parent_sha256"], digest)
    common.assert_exact_cells(settings["environment_sha256"], sidecar)


def _projection(settings, state, register, step):
    import run_projection_groups_registered as script

    from populace_dynamics.cola_track_a import TrackAConfig
    from populace_dynamics.fra68_track import FRA68Config
    from populace_dynamics.group_breakdowns import cola, fra68

    test = settings["test"]
    if test == "cola":
        config, reproduce = TrackAConfig(), cola.reproduce_cola
    else:
        config, reproduce = FRA68Config(), fra68.reproduce_fra68
    cr.check_policy(settings, config)
    script._check_specification(test, None, config)
    common.assert_sha256(
        ROOT / "docs/design/nasi_projection_groups_posthoc.md",
        script.POSTHOC_SPECIFICATION_SHA256,
    )
    parent, expected, digest = script._parent(test)
    _binding(settings, parent, state, script.PARENT_SHA256[test], digest)
    step("inputs")
    inputs, environment, raw, _ = script.build_registered_inputs(
        test, config, parent=parent, expected_environment=expected
    )
    step("replay")
    replay = reproduce(
        inputs,
        config=config,
        registration_pointer=parent["registration_pointer"],
        check_committed_parameters=True,
    )
    common.verify_reproduction(replay, parent)
    common.assert_exact_cells(replay.result["config"], config.as_dict())
    step("attributes")
    pop = cr.people(replay, inputs, config=config, raw_inputs=raw)
    step("tabulation")
    return (
        cr.tabulate(
            pop,
            settings,
            register,
            registration_pointer=state.registration_pointer,
        ),
        environment,
    )


def _uniform_cut(settings, state, register, step):
    import run_projection_groups_registered as projection
    import run_track_u_groups_registered as script

    from populace_dynamics.cohorts import age67
    from populace_dynamics.estimates import adjusted_poverty as ap
    from populace_dynamics.group_breakdowns import uniform_cut
    from populace_dynamics.ss import params as ss_params
    from populace_dynamics.uniform_cut_track_u import rows, runner

    cr.check_policy(settings)
    committed = uniform_cut.load_committed_artifact()
    sidecar = uniform_cut.BASE_ARTIFACT.with_suffix(".env.json")
    digest = common.assert_sha256(sidecar, script.SIDECAR_SHA256)
    _binding(
        settings, committed, state, uniform_cut.BASE_ARTIFACT_SHA256, digest
    )
    expected = json.loads(sidecar.read_text())["environment"]
    block = rows.specification_block()
    parent = projection._script_module("run_track_u_registered")
    parent.check_specification_ratified(block)
    common.assert_exact_cells(
        committed["checks"]["specification_rows"],
        rows.check_rows_against_block(block),
    )
    common.assert_exact_cells(
        committed["checks"]["max_rulings"],
        rows.check_rulings_against_block(block),
    )
    common.assert_sha256(
        rows.SPECIFICATION_PATH, committed["specification"]["sha256"]
    )
    revision = script.check_parameter_checkout()
    ssa = ss_params.load_ssa_parameters()
    environment = common.environment(ssa_parameters_revision=revision)
    script.check_environment(environment, expected)
    step("inputs")
    parameters = runner.committed_parameters(ap.load_poverty_thresholds())
    inputs = age67.load_age67_inputs()
    parent.check_headline(committed["headline"]["row"], inputs)
    step("replay")
    row = cr.checked_cut(
        inputs,
        parameters,
        committed,
        ap.REGISTERED_REAL,
        state.registration_pointer,
    )
    step("attributes")
    pop = cr.people(row, inputs, params=ssa)
    step("tabulation")
    return (
        cr.tabulate(
            pop,
            settings,
            register,
            registration_pointer=state.registration_pointer,
        ),
        environment,
    )


def _minimum(settings, state, register, step):
    import run_min_benefit_groups_registered as script

    from populace_dynamics.group_breakdowns import min_benefit

    cr.check_policy(settings)
    parent = min_benefit.load_parent_artifact()
    digest = common.assert_sha256(
        parent.path.with_suffix(".env.json"), settings["environment_sha256"]
    )
    _binding(settings, parent.document, state, parent.sha256, digest)
    min_benefit.check_parent_binding(
        parent,
        specification_sha256=common.file_sha256(script.M1_SPECIFICATION_PATH),
    )
    script.check_specification_for_registered_run(script.m1_parameter_block())
    # Copy only. The parameter revision describes the parent computation.
    revision = parent.sidecar["environment"]["policyengine_us_parameters"][
        "revision"
    ]
    environment = common.environment(ssa_parameters_revision=revision)
    script.check_environment(environment, parent.sidecar)
    step("copy")
    blocks = cr.minimum_blocks(parent.document, register)
    return cr.Results(settings, blocks, None, {}), environment


def _arguments(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test", choices=tuple(cr.SETTINGS), required=True)
    parser.add_argument("--registered-commit", required=True)
    parser.add_argument("--registration-pointer", required=True)
    parser.add_argument("--output", type=Path)
    return parser.parse_args(argv)


def main(argv=None):
    current = "arguments"
    screen = sys.stdout

    def step(name):
        nonlocal current
        current = name
        print(name, file=screen, flush=True)

    try:
        with (
            contextlib.redirect_stdout(io.StringIO()) as captured,
            contextlib.redirect_stderr(io.StringIO()),
        ):
            args = _arguments(argv)
            step("settings")
            settings = cr.SETTINGS[args.test]
            cr.check_settings(settings)
            step("preflight")
            output = args.output or ROOT / "runs" / (args.test + SUFFIX)
            if not output.name.endswith(SUFFIX):
                raise ValueError("output suffix")
            state = common.preflight(
                registration_pointer=args.registration_pointer,
                registered_commit=args.registered_commit,
                output=output,
                root=ROOT,
            )
            with cr.guide_guard(ROOT) as check_guide:
                step("verification")
                register = compared_tables.load_register()
                run = {
                    "minimum_benefit": _minimum,
                    "uniform_cut": _uniform_cut,
                }.get(args.test, _projection)
                results, environment = run(settings, state, register, step)
                step("disclosure")
                registration = dict(
                    pointer=state.registration_pointer,
                    commit=state.registered_commit,
                )
                marks = cr.suppress(results)
                document = cr.public_document(
                    results, marks, register, registration=registration
                )
                cr.check_public(
                    document, results, register, registration=registration
                )
                check_guide()
                step("write")
                common.write_artifact_pair(
                    output=state.output_path,
                    artifact=document,
                    environment=environment,
                )
    except KeyboardInterrupt as error:
        print(current, type(error).__name__, file=sys.stderr)
        return 130
    except (Exception, SystemExit) as error:
        if isinstance(error, SystemExit) and error.code == 0:
            if current == "arguments":
                screen.write(captured.getvalue())
            return 0
        print(current, type(error).__name__, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
