"""Install the import guard for the PSID readers and their tests.

PSID use follows the project's data-access record.
"""

from tests.barred_imports import install

GUARD = install(
    "populace_dynamics.data.psid_completed_schooling",
    "populace_dynamics.data.psid_setup_verifier",
    "populace_dynamics.data.psid_work_hours",
    "populace_dynamics.data.psid_work_hours_registry",
    "populace_dynamics.data.psid_worker_status",
    "populace_dynamics.data.psid_worker_status_registry",
    "tests.psid_readers",
)
