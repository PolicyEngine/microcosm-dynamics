set -u
bad=0
echo '=== builds-r1-20'; k=$(mktemp -d); xargs -d '\n' cp --parents -t $k < kit-builds-r1-20.txt || bad=1; cp -r kit-builds-r1-20/. $k/
(cd $k && env PYTHONPATH=$k/src:$k PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 POPULACE_DYNAMICS_EPUF_DIR=/nonexistent/x POPULACE_DYNAMICS_PSID_DIR=/nonexistent/x python -c 'import populace_dynamics; print(populace_dynamics.__file__)' && env PYTHONPATH=$k/src:$k PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 POPULACE_DYNAMICS_EPUF_DIR=/nonexistent/x POPULACE_DYNAMICS_PSID_DIR=/nonexistent/x python -m pytest -q -p no:xdist -p no:cacheprovider -p no:warnings --capture=sys tests/test_benefit_rules.py tests/test_disabled_worker_deaths_check.py tests/test_old_benefit_rules.py tests/test_projected_deaths_check.py) || bad=1
exit $bad
