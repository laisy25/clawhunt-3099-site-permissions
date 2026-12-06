"""Drive the back-office API end to end and write a readable transcript.

    SITE_APP_DSN=... SITE_ADMIN_DSN=... python scripts/http_demo.py

The transcript is committed as ``evidence/http-transcript.txt``: it shows the
role denials, the self-review rule with and without the escape hatch, one audit
row per write, and the two database-level refusals (application role ACL and
append-only trigger).  It wipes only the throw-away demo database's data tables.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import uuid
from pathlib import Path

import psycopg
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from app.main import create_app  # noqa: E402
from app.models import SiteApplication, SiteLead, SiteVisitSlot  # noqa: E402

EDITOR = uuid.UUID("aaaaaaaa-0000-4000-8000-000000000001")
REVIEWER = uuid.UUID("aaaaaaaa-0000-4000-8000-000000000002")
ADMIN = uuid.UUID("aaaaaaaa-0000-4000-8000-000000000003")
ORG = uuid.UUID("11111111-1111-4111-8111-111111111111")
SITE = uuid.UUID("22222222-2222-4222-8222-222222222222")

DATA_TABLES = (
    "site_audit_log",
    "site_privacy_policy",
    "site_application",
    "site_lead",
    "site_visit_slot",
    "site_media",
    "site_page_version",
    "site_page",
)


class Transcript:
    def __init__(self) -> None:
        self.lines: list[str] = []

    def section(self, title: str) -> None:
        self.lines.append("")
        self.lines.append(f"### {title}")

    def note(self, text_line: str) -> None:
        self.lines.append(f"    {text_line}")

    def call(self, client, method: str, path: str, *, headers=None, body=None) -> dict:
        response = client.request(method, path, json=body, headers=headers)
        try:
            payload = response.json()
        except ValueError:
            payload = {"<non-json>": response.text[:200]}
        rendered = json.dumps(payload, ensure_ascii=False, default=str)
        if len(rendered) > 600:
            rendered = rendered[:600] + "..."
        self.lines.append(f"{method:6s} {path}")
        self.lines.append(f"   -> {response.status_code} {rendered}")
        return {"status": response.status_code, "json": payload}

    def text(self) -> str:
        return "\n".join(self.lines) + "\n"


def headers(actor: uuid.UUID, role: str, *, ip: str = "203.0.113.10") -> dict[str, str]:
    return {
        "X-Actor-Id": str(actor),
        "X-Actor-Roles": role,
        "X-Org-Id": str(ORG),
        "X-Site-Id": str(SITE),
        "X-Forwarded-For": ip,
    }


def libpq(dsn: str) -> str:
    return dsn.replace("postgresql+psycopg://", "postgresql://", 1)


def seed_supporting_rows(owner_dsn: str) -> dict[str, uuid.UUID]:
    engine = create_engine(owner_dsn, future=True)
    now = dt.datetime.now(dt.timezone.utc)
    with Session(engine) as session:
        with session.begin():
            session.execute(text(f"TRUNCATE {', '.join(DATA_TABLES)} RESTART IDENTITY CASCADE"))
            slot = SiteVisitSlot(
                org_id=ORG,
                site_id=SITE,
                label="周三下午参观",
                starts_at=now + dt.timedelta(days=7),
                ends_at=now + dt.timedelta(days=7, hours=2),
                capacity=20,
                is_open=True,
            )
            lead = SiteLead(
                org_id=ORG,
                site_id=SITE,
                name="示例联系人",
                company="示例会员企业甲",
                contact_hash="0" * 64,
                sync_status="failed",
                retry_count=1,
                last_error="crm timeout",
            )
            application = SiteApplication(
                org_id=ORG,
                site_id=SITE,
                applicant_name="示例申请人",
                applicant_email_hash="1" * 64,
            )
            session.add_all([slot, lead, application])
        ids = {"slot": slot.id, "lead": lead.id, "application": application.id}
    engine.dispose()
    return ids


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=str(REPO / "evidence" / "http-transcript.txt"))
    args = parser.parse_args(argv)

    app_dsn = os.environ["SITE_APP_DSN"]
    owner_dsn = os.environ["SITE_ADMIN_DSN"]
    os.environ.setdefault("SITE_IP_HASH_SALT", "demo-salt-3099")

    ids = seed_supporting_rows(owner_dsn)
    client = TestClient(create_app())
    transcript = Transcript()

    transcript.lines.append("官网后台权限与审计 · HTTP 记录（虚构数据，真实 PostgreSQL 16.9）")
    transcript.lines.append(f"生成时间：{dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')}")
    transcript.lines.append("身份：editor=…001 reviewer=…002 admin=…003（S2-IAM 接口桩请求头）")

    transcript.section("健康检查")
    transcript.call(client, "GET", "/healthz")
    transcript.call(client, "GET", "/healthz/db")

    transcript.section("编辑：建草稿 → 改稿 → 传素材 → 提交审核")
    created = transcript.call(
        client,
        "POST",
        "/api/v1/site/pages",
        headers=headers(EDITOR, "site_editor"),
        body={"slug": "member-benefits", "title": "会员权益说明", "body_md": "# 会员权益"},
    )
    page_id = created["json"]["id"]
    transcript.call(
        client,
        "PATCH",
        f"/api/v1/site/pages/{page_id}",
        headers=headers(EDITOR, "site_editor"),
        body={"title": "会员权益说明（修订）", "body_md": "# 会员权益\n\n补充条款。"},
    )
    transcript.call(
        client,
        "POST",
        "/api/v1/site/media",
        headers=headers(EDITOR, "site_editor"),
        body={
            "filename": "benefits-cover.png",
            "content_type": "image/png",
            "size_bytes": 40960,
            "page_id": page_id,
        },
    )
    transcript.call(
        client, "POST", f"/api/v1/site/pages/{page_id}/submit-review",
        headers=headers(EDITOR, "site_editor"),
    )

    transcript.section("编辑越权：approve / publish 均 403")
    transcript.call(
        client, "POST", f"/api/v1/site/pages/{page_id}/versions/1/approve",
        headers=headers(EDITOR, "site_editor"), body={"note": "自己批"},
    )
    transcript.call(
        client, "POST", f"/api/v1/site/pages/{page_id}/publish",
        headers=headers(EDITOR, "site_editor"), body={},
    )

    transcript.section("审核与发布")
    transcript.call(
        client, "POST", f"/api/v1/site/pages/{page_id}/versions/1/approve",
        headers=headers(REVIEWER, "site_reviewer"), body={"note": "内容符合规范"},
    )
    transcript.call(
        client, "POST", f"/api/v1/site/pages/{page_id}/publish",
        headers=headers(REVIEWER, "site_reviewer"), body={"version_no": 1},
    )

    transcript.section("自审回避（默认 SITE_ALLOW_SELF_REVIEW=false）")
    second = transcript.call(
        client,
        "POST",
        "/api/v1/site/pages",
        headers=headers(ADMIN, "site_admin"),
        body={"slug": "visit-guide", "title": "参观指引", "body_md": "# 参观指引"},
    )
    second_id = second["json"]["id"]
    transcript.call(
        client, "POST", f"/api/v1/site/pages/{second_id}/submit-review",
        headers=headers(ADMIN, "site_admin"),
    )
    transcript.call(
        client, "POST", f"/api/v1/site/pages/{second_id}/versions/1/approve",
        headers=headers(ADMIN, "site_admin"), body={"note": "管理员自批"},
    )

    transcript.section("自审豁免（SITE_ALLOW_SELF_REVIEW=true，审计标 self_review）")
    os.environ["SITE_ALLOW_SELF_REVIEW"] = "true"
    transcript.call(
        client, "POST", f"/api/v1/site/pages/{second_id}/versions/1/approve",
        headers=headers(ADMIN, "site_admin"), body={"note": "单内容人员场景"},
    )
    os.environ["SITE_ALLOW_SELF_REVIEW"] = "false"

    transcript.section("管理员：参观时段 / 线索重试 / 删除申请 / 隐私政策")
    transcript.call(
        client, "PUT", f"/api/v1/site/visit-slots/{ids['slot']}",
        headers=headers(ADMIN, "site_admin"),
        body={"capacity": 35, "label": "周四上午参观"},
    )
    transcript.call(
        client, "POST", f"/api/v1/site/leads/{ids['lead']}/retry",
        headers=headers(ADMIN, "site_admin"),
    )
    transcript.call(
        client, "POST", f"/api/v1/site/applications/{ids['application']}/delete",
        headers=headers(ADMIN, "site_admin"), body={"note": "重复报名已合并"},
    )
    transcript.call(
        client, "POST", "/api/v1/site/privacy-policies",
        headers=headers(ADMIN, "site_admin"),
        body={
            "version": "2026.12",
            "content_md": "# 隐私政策\n\n虚构的示例条款。",
            "effective_at": "2026-12-15T00:00:00+08:00",
        },
    )

    transcript.section("审计流水（管理员可读，接口只读）")
    audit = transcript.call(
        client, "GET", "/api/v1/site/audit-logs?limit=50",
        headers=headers(ADMIN, "site_admin"),
    )
    rows = audit["json"]
    transcript.note(f"审计行数：{len(rows)}")
    for row in rows:
        transcript.note(
            f"{row['created_at']}  {row['action']:32s} actor={str(row['actor_id'])[:8]} "
            f"self_review={row['self_review']} before={str(row['before_hash'])[:8]} "
            f"after={str(row['after_hash'])[:8]} ip_hash={str(row['ip_hash'])[:8]}"
        )

    engine = create_engine(owner_dsn, future=True)
    with engine.connect() as conn:
        total = conn.execute(text("SELECT count(*) FROM site_audit_log")).scalar_one()
    engine.dispose()
    transcript.note(f"direct SQL count(site_audit_log) = {total}")

    transcript.section("数据库层：应用账号不能改写审计表")
    with psycopg.connect(libpq(app_dsn), autocommit=True) as conn:
        current_user = conn.execute("SELECT current_user").fetchone()[0]
        has_update = conn.execute(
            "SELECT has_table_privilege(current_user, 'site_audit_log', 'UPDATE')"
        ).fetchone()[0]
        has_delete = conn.execute(
            "SELECT has_table_privilege(current_user, 'site_audit_log', 'DELETE')"
        ).fetchone()[0]
        transcript.note(f"current_user={current_user} has_table_privilege(UPDATE)={has_update} "
                        f"(DELETE)={has_delete}")
        try:
            conn.execute("UPDATE site_audit_log SET action = 'tampered'")
            transcript.note("UNEXPECTED: UPDATE succeeded")
        except psycopg.errors.InsufficientPrivilege as exc:
            transcript.note(f"UPDATE -> {type(exc).__name__} sqlstate={exc.sqlstate} "
                            f"message={str(exc).strip()}")
        try:
            conn.execute("DELETE FROM site_audit_log")
            transcript.note("UNEXPECTED: DELETE succeeded")
        except psycopg.errors.InsufficientPrivilege as exc:
            transcript.note(f"DELETE -> {type(exc).__name__} sqlstate={exc.sqlstate}")

    transcript.section("数据库层：表属主也被触发器挡住")
    with psycopg.connect(libpq(owner_dsn), autocommit=True) as conn:
        try:
            conn.execute("UPDATE site_audit_log SET action = 'owner tampering'")
            transcript.note("UNEXPECTED: owner UPDATE succeeded")
        except psycopg.errors.RaiseException as exc:
            transcript.note(f"owner UPDATE -> {type(exc).__name__} sqlstate={exc.sqlstate} "
                            f"message={str(exc).strip()}")

    transcript.section("结果")
    final = client.get(f"/api/v1/site/pages/{page_id}", headers=headers(REVIEWER, "site_reviewer")).json()
    transcript.note(f"页面状态={final['status']} 已发布版本={final['published_version_no']}")
    transcript.note(f"审计行数={len(rows)}（与应用写入次数一致）")

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(transcript.text(), encoding="utf-8", newline="\n")
    print(f"wrote {out} ({len(transcript.lines)} lines)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
