"""Re-check the committed evidence files against each other.

    python scripts/verify_evidence.py

Exits non-zero if a check fails.  It does not re-run the tests (that would just
rewrite the files under examination); it verifies that what is committed is
internally consistent: the pytest summary, the four acceptance test names, the
schema ACL for the audit table, the runtime privilege probes and the HTTP
transcript markers.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
EVIDENCE = REPO / "evidence"

REQUIRED_TEST_NAMES = (
    "test_editor_calling_approve_returns_403",
    "test_admin_cannot_approve_own_submitted_version",
    "test_env_flag_allows_self_review_and_marks_the_audit_row",
    "test_write_endpoint_appends_exactly_one_audit_row",
    "test_app_role_cannot_update_audit_log",
    "test_app_role_privilege_matrix",
)

checks: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str) -> None:
    checks.append((name, ok, detail))


def read(path: Path) -> str:
    if not path.exists():
        return ""
    return path.read_text(encoding="utf-8", errors="replace")


tests = read(EVIDENCE / "tests.txt")
summary = ""
match = None
for line in reversed(tests.splitlines()):
    found = re.search(r"(\d+) passed(?:, (\d+) failed)?", line)
    if found:
        match = found
        summary = line.strip()
        break
check(
    "tests.txt has a pytest summary line",
    bool(match),
    summary[:120] if summary else "empty",
)
if match:
    passed = int(match.group(1))
    failed = int(match.group(2) or 0)
    check("tests.txt: at least 90 tests passed", passed >= 90, f"{passed} passed")
    check("tests.txt: no failures", failed == 0, f"{failed} failed")
    for name in REQUIRED_TEST_NAMES:
        check(f"tests.txt mentions {name}", name in tests, "found" if name in tests else "missing")

version = read(EVIDENCE / "pg-version.txt")
check("pg-version.txt: PostgreSQL 16", "PostgreSQL 16" in version, version.splitlines()[0] if version else "empty")
check("pg-version.txt: app role is not superuser", "site3099_app: login=True superuser=False" in version, "")
check("pg-version.txt: owner role is not superuser", "site3099_owner: login=True superuser=False" in version, "")

ddl = read(EVIDENCE / "pg-ddl.sql")
check("pg-ddl.sql: audit table exists", "CREATE TABLE public.site_audit_log" in ddl, "")
check(
    "pg-ddl.sql: app role has SELECT,INSERT on the audit table",
    "GRANT SELECT,INSERT ON TABLE public.site_audit_log TO site3099_app" in ddl,
    "",
)
check(
    "pg-ddl.sql: app role has no UPDATE/DELETE grant on the audit table",
    "GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE public.site_audit_log" not in ddl,
    "",
)
check(
    "pg-ddl.sql: append-only trigger present",
    "trg_site_audit_log_append_only" in ddl and "BEFORE DELETE OR UPDATE ON public.site_audit_log" in ddl,
    "",
)

privileges = read(EVIDENCE / "privileges.txt")
for privilege in ("SELECT: True", "INSERT: True", "UPDATE: False", "DELETE: False", "TRUNCATE: False"):
    check(f"privileges.txt: site_audit_log {privilege}", privilege in privileges, "")
check("privileges.txt: app role gets SQLSTATE 42501", "sqlstate=42501" in privileges, "")
check("privileges.txt: permission denied message", "permission denied for table site_audit_log" in privileges, "")
check("privileges.txt: owner blocked by trigger", "append-only" in privileges, "")
check("privileges.txt: audit rows counted", "site_audit_log rows:" in privileges, "")

transcript = read(EVIDENCE / "http-transcript.txt")
check("http-transcript.txt: exists", bool(transcript), "")
check(
    "http-transcript.txt: editor approve denied",
    "POST   /api/v1/site/pages/" in transcript and '"code": "permission_denied"' in transcript,
    "",
)
check(
    "http-transcript.txt: self review denied",
    '"code": "self_review_forbidden"' in transcript,
    "",
)
check(
    "http-transcript.txt: self-review escape hatch exercised",
    "self_review=True" in transcript,
    "",
)
check("http-transcript.txt: runs as site3099_app", "current_user=site3099_app" in transcript, "")
check(
    "http-transcript.txt: records ACL refusal",
    "has_table_privilege(UPDATE)=False" in transcript and "sqlstate=42501" in transcript,
    "",
)

failed = [c for c in checks if not c[1]]
for name, ok, detail in checks:
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  [{detail}]" if detail else ""))
print(f"\n{len(checks) - len(failed)}/{len(checks)} checks passed")
sys.exit(1 if failed else 0)
