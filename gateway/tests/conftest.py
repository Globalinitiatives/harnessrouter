"""The gateway's test environment, set once, before any test module imports `app`.

`app` reads its configuration at import and never again, so whichever test module imports it
first decides the environment for the whole run. Three files (database, media, media_attack) each
set a full environment at the top and relied on being that first module; any new file sorting
before `test_database_mcp.py` that imported `app` bare silently won the race with no environment,
and 100+ tests in those files failed on collection order alone. pytest loads conftest before any
test module, so this is the one place the environment lives. The per-file `os.environ.update`
blocks still run, later and harmlessly: same keys, and each keeps its own data directory."""
import os
import tempfile

_DATA = tempfile.mkdtemp(prefix="hr-gwtest-")
os.environ.update({
    "HR_BACKING": "local",
    "HR_DATA_DIR": _DATA,
    "HARNESS_WORKSPACE": os.path.join(_DATA, "workspaces"),
    "HR_SECRET_KEY": "test-passphrase-not-a-real-one",
    "HARNESS_INTERNAL_KEY": "test-internal-key",
    "HARNESS_GLOBAL_TENANT": "global",
    "HARNESS_PUBLIC_BASE_URL": "https://gateway.example",
    "HR_POOL_AUTH": "none",
    "HR_IDENTITY_MODE": "off",
    "HR_MEDIA_SWEEP_S": "3600",
    # Explicit OFF, not merely unset. The Workplane multi-user layer is ON in the deployed
    # Console (phase6_gateway.sh exports HR_WORKPLANE_USERS=1), and pytest does not scrub the
    # environment -- os.environ.update below only overrides the keys it names. So a developer or
    # CI job exporting the instance variables inherits them here.
    #
    # That inheritance is not cosmetic. tests/test_workspaces.py is an UPSTREAM suite exercising the
    # workspace registry with no Workplane identity headers, and `wp-workspace-gate` correctly
    # requires a signed-in person to create a workspace -- an unowned one would be shared with the
    # whole org on its first read. With the flag inherited as 1, four of those tests returned 401
    # and the suite read as "4 failed, 1002 passed", which briefly sent the investigation after a
    # key-administration regression that was actually an environment leak in the opposite
    # direction.
    #
    # Pinning it states the contract: these tests describe the COMPAT path, and Workplane behaviour
    # is covered by tests/test_workplane_*.py, which set the flag themselves.
    "HR_WORKPLANE_USERS": "0",
})
