"""Rule/permission seed.

The IAM module (S2-IAM) owns roles and permission points; this ticket ships the
provisionable seed for the three site roles.  ``seed_roles`` is idempotent and
is run by ``scripts/bootstrap_db.py`` after the migration, so a fresh
environment has exactly the matrix that ``app/permissions.py`` enforces.
"""

from __future__ import annotations

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from .permissions import PERMISSIONS, ROLE_NAMES
from .models import SitePermission, SiteRole, SiteRolePermission

ROLE_DESCRIPTIONS = {
    "site_editor": "官网内容编辑：草稿、媒体上传、提交审核",
    "site_reviewer": "官网内容审核：通过/驳回、发布、回滚",
    "site_admin": "官网管理员：编辑与审核全部权限，加配置、重试、删除申请、隐私政策发布",
}


def seed_roles(db: Session) -> None:
    for role in sorted(ROLE_NAMES):
        stmt = insert(SiteRole).values(name=role, description=ROLE_DESCRIPTIONS[role])
        db.execute(
            stmt.on_conflict_do_update(
                index_elements=[SiteRole.name], set_={"description": stmt.excluded.description}
            )
        )

    for name, action in sorted(PERMISSIONS.items()):
        stmt = insert(SitePermission).values(name=name, description=action.description)
        db.execute(
            stmt.on_conflict_do_update(
                index_elements=[SitePermission.name],
                set_={"description": stmt.excluded.description},
            )
        )

    # Full re-provision of the role/permission mapping: the code matrix wins.
    db.execute(delete(SiteRolePermission))
    rows = [
        {"role_name": role, "permission_name": name}
        for name, action in sorted(PERMISSIONS.items())
        for role in sorted(action.roles)
    ]
    db.execute(insert(SiteRolePermission).values(rows))
    db.commit()


def seeded_matrix(db: Session) -> dict[str, set[str]]:
    rows = db.execute(
        select(SiteRolePermission.role_name, SiteRolePermission.permission_name)
    ).all()
    matrix: dict[str, set[str]] = {role: set() for role in ROLE_NAMES}
    for role_name, permission_name in rows:
        matrix.setdefault(role_name, set()).add(permission_name)
    return matrix
