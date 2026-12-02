"""WORKPLANE: source-level honesty test for the grant module's docstrings.

A docstring that contradicts its own module is a defect, because the docstring is what a
later reader trusts about the authorization model. Two places in the grant module were
written before Step 7 and were never revisited:

1. `can_surface` claims "Administrators pass implicitly; everyone else needs an explicit
   allow." That is false, and it is false in the direction that matters: the function
   delegates straight to `can_instance`, which has no administrator step. A bare
   administrator holding no grants is REFUSED, and a plain user granted `access_admin`
   is SERVED. The prose describes exactly the pre-Step-7 model and would lead a reader to
   reintroduce the bypass.

2. The `BUILTIN_GROUPS` comment claims "DELIBERATELY NO AUTO-ENROLMENT ... the role stays
   the bypass." Both halves are now wrong. `UserStore._seed_administrator` (in
   `workplane_users.py`) grants the `administrators` group to every new or promoted
   administrator, and the lockout guard (L9) bounds administrator actions by grants. The
   role no longer bypasses anything.

Each correction is pinned against the ACTUAL applied source, and each is paired with a
BEHAVIOUR assertion -- so reverting the docstring while keeping the fix fails here, and
reverting the fix while keeping the docstring fails here too. A test that only greps
prose would happily pass over a codebase where the comment and the code disagree in the
other direction.

ONE DELIBERATE OMISSION, because a wrong test is worse than no test. An earlier draft of
this file also asserted that `list_harnesses` must narrow by grant via `_wp_filter_rows`
and must stop calling itself "member-agnostic". That premise was checked against the
source and is FALSE: `list_harnesses` and `list_harnesses_public` genuinely are
org-scoped and member-agnostic, and `list_harnesses` gates on `_owned_org(request, org)`
-- a real ownership check, not a permission filter. There is no `_wp_filter_rows` symbol
anywhere in the applied gateway. That assertion would have demanded a behaviour change
dressed up as a documentation fix, so it is not here.
"""
import inspect
import re

# Imported from the applied tree: this file is declared in the manifest and runs there.
import workplane_grants as G


# ── 1. can_surface no longer claims administrators pass implicitly ───────────────
def test_can_surface_does_not_claim_administrators_pass_implicitly():
    doc = inspect.getdoc(G.can_surface) or ""
    assert "administrators pass implicitly" not in doc.lower(), (
        "can_surface still claims administrators pass implicitly — Step 7 reversed that "
        "bypass. The function delegates to can_instance, which has no administrator step."
    )


def test_can_surface_delegates_to_can_instance():
    """The corrected prose says can_surface calls can_instance — assert the call exists.

    This is the behaviour half of the pair above. Without it, the fix could be "delete the
    sentence" rather than "make the code match the prose", and the surface would then be
    gated by whatever `can_surface` did instead.
    """
    src = inspect.getsource(G.can_surface)
    assert "can_instance" in src, "can_surface must delegate to can_instance, not short-circuit"

    # And there must be no administrator/role short-circuit IN FRONT OF that delegation.
    #
    # Asserted on the CODE, with the docstring stripped — the corrected prose necessarily
    # contains the word "administrator" ("An administrator holding no grants is refused"),
    # so grepping the whole source fails for exactly the fix it is meant to protect. That is the
    # `code()` discipline the UI suites already use: comments describe, they do not implement.
    body = src.split('"""', 2)[-1] if src.count('"""') >= 2 else src
    assert not re.search(r"\.administrator\b|role\s*==", body), (
        "can_surface must not branch on the administrator role — that is the bypass Step 7 "
        "removed, and a comment is not an implementation"
    )


# ── 2. The BUILTIN_GROUPS comment no longer claims the bypass ────────────────────
# It is a `#:` comment block rather than a docstring, so it is source-inspected.
def test_builtin_group_comment_does_not_claim_the_bypass():
    src = inspect.getsource(G)
    m = re.search(r"(?:#[^\n]*\n)+?BUILTIN_GROUPS\s*:", src)
    assert m, "could not locate the BUILTIN_GROUPS comment block"
    comment = m.group(0)
    assert "DELIBERATELY NO AUTO-ENROLMENT" not in comment, (
        "the BUILTIN_GROUPS comment still claims no auto-enrolment — "
        "UserStore._seed_administrator grants this group to every new or promoted "
        "administrator."
    )
    assert "the role stays the bypass" not in comment, (
        "the comment still claims 'the role stays the bypass' — Step 7 and the lockout "
        "guard (L9) bound administrator actions by grants instead."
    )


def test_administrators_are_actually_enrolled():
    """The behaviour half of the pair above, asserted against the module that does it.

    Asserted as SOURCE rather than by driving the store: the point is that the
    auto-enrolment path still EXISTS, so the corrected comment has something true to
    describe. Removing the call would leave the comment accurate and new administrators
    unable to reach the permissions workspace at all.
    """
    import workplane_users as U

    src = inspect.getsource(U.UserStore._seed_administrator)
    assert "administrators" in src, (
        "_seed_administrator must still grant the `administrators` group"
    )
    assert "grant_instance" in src, (
        "the enrolment must go through the grant store, not a bespoke write — otherwise "
        "the group would not be visible or revocable in the same UI as every other bundle"
    )
    # And it is wired to the create and promote paths, not merely defined.
    full = inspect.getsource(U)
    assert full.count("_seed_administrator(") >= 3, (
        "_seed_administrator must be called on both the create and the promote path; a "
        "definition with no call sites enrols nobody"
    )


# ── 3. No administrator bypass reappears anywhere in the grant predicates ─────────
def test_grant_predicates_do_not_branch_on_the_administrator_role():
    """Step 7 made `role == administrator` confer nothing.

    Asserted across the whole module rather than per-function, because the bypass is
    trivially reintroduced by adding a branch to whichever predicate was not being read
    this week. A single `administrator` comparison in a predicate would make the answer
    depend on the role rather than the grants, which is the exact model §58 replaced.
    """
    predicates = [G.can_instance, G.can_surface, G.can_manage_grants]
    for fn in predicates:
        src = inspect.getsource(fn)
        assert not re.search(r"\.administrator\b|role\s*==\s*[\"']administrator[\"']", src), (
            f"{fn.__name__} must decide by grants only; a role check here is the bypass "
            "Step 7 removed"
        )