"""The permission matrix is a contract: every route declares one point, every
point is enforced, and the provisionable seed matches the code."""

from __future__ import annotations

import pytest

from app.main import create_app
from app.permissions import (
    ENDPOINT_ACTIONS,
    PERMISSIONS,
    PUBLIC_ENDPOINTS,
    ROLE_ADMIN,
    ROLE_EDITOR,
    ROLE_NAMES,
    ROLE_REVIEWER,
    permissions_for,
)
from app.seed import seeded_matrix
from helpers import walk_routes


def _api_routes() -> list[tuple[str, str, object]]:
    app = create_app()
    rows = []
    for route in walk_routes(app.routes):
        if not hasattr(route, "methods") or not hasattr(route, "path"):
            continue
        for method in sorted(set(route.methods) - {"HEAD", "OPTIONS"}):
            rows.append((method, route.path, route))
    return rows


def _required_actions(dependant) -> list[str]:
    found: list[str] = []
    for sub in dependant.dependencies:
        action = getattr(sub.call, "required_action", None)
        if action is not None:
            found.append(action)
        found.extend(_required_actions(sub))
    return found


def test_every_route_is_covered_by_the_registry() -> None:
    missing = [
        (method, path)
        for method, path, _ in _api_routes()
        if (method, path) not in ENDPOINT_ACTIONS and (method, path) not in PUBLIC_ENDPOINTS
    ]
    assert missing == [], f"routes without a declared permission point: {missing}"


def test_registry_has_no_phantom_routes() -> None:
    live = {(method, path) for method, path, _ in _api_routes()}
    phantom = sorted(set(ENDPOINT_ACTIONS) - live)
    assert phantom == [], f"declared but not routed: {phantom}"


def test_every_route_is_guarded_by_its_declared_action() -> None:
    for method, path, route in _api_routes():
        expected = ENDPOINT_ACTIONS.get((method, path))
        if expected is None:
            continue  # public endpoint
        actions = _required_actions(route.dependant)
        assert actions == [expected], (
            f"{method} {path} should require {expected!r}, route wires {actions!r}"
        )


def test_every_declared_action_exists() -> None:
    unknown = sorted(set(ENDPOINT_ACTIONS.values()) - set(PERMISSIONS))
    assert unknown == [], f"routes point at unknown permission points: {unknown}"


def test_roles_are_exactly_the_three_contracted_roles() -> None:
    assert ROLE_NAMES == {ROLE_EDITOR, ROLE_REVIEWER, ROLE_ADMIN}


def test_editor_permissions_are_draft_scoped() -> None:
    editor = permissions_for(ROLE_EDITOR)
    assert {
        "site.page.create",
        "site.page.edit",
        "site.media.upload",
        "site.page.submit_review",
    } <= editor
    # Nothing that decides publication or administration.
    assert editor.isdisjoint(
        {
            "site.page.approve",
            "site.page.reject",
            "site.page.publish",
            "site.page.rollback",
            "site.visit_slot.configure",
            "site.lead.retry",
            "site.application.delete",
            "site.privacy_policy.publish",
            "site.audit.read",
        }
    )


def test_reviewer_permissions_are_review_scoped() -> None:
    reviewer = permissions_for(ROLE_REVIEWER)
    assert {
        "site.page.approve",
        "site.page.reject",
        "site.page.publish",
        "site.page.rollback",
    } <= reviewer
    assert reviewer.isdisjoint(
        {
            "site.page.create",
            "site.page.edit",
            "site.media.upload",
            "site.page.submit_review",
            "site.visit_slot.configure",
            "site.lead.retry",
            "site.application.delete",
            "site.privacy_policy.publish",
        }
    )


def test_admin_is_a_superset_of_editor_and_reviewer() -> None:
    admin = permissions_for(ROLE_ADMIN)
    assert admin == set(PERMISSIONS), "site_admin must hold every permission point"
    assert permissions_for(ROLE_EDITOR) | permissions_for(ROLE_REVIEWER) <= admin


def test_seeded_matrix_equals_code_matrix(owner_session) -> None:
    seeded = seeded_matrix(owner_session)
    expected = {role: set(permissions_for(role)) for role in ROLE_NAMES}
    assert seeded == expected


@pytest.mark.parametrize("action", sorted(PERMISSIONS))
def test_action_has_roles_and_description(action: str) -> None:
    entry = PERMISSIONS[action]
    assert entry.roles, f"{action} has no roles"
    assert entry.roles <= ROLE_NAMES
    assert entry.description.strip()
