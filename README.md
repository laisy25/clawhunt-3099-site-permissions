# 会员空间平台 · 官网后台权限与操作审计（S4-SITE-037）

三个后台角色（`site_editor` / `site_reviewer` / `site_admin`）、统一权限依赖项、
审核回避规则与"只追加"审计表。FastAPI + SQLAlchemy 2 + Alembic + PostgreSQL 16，
真实数据库跑通，包含每个后台接口的越权用例与数据库层权限验证。

## 交付内容

```
app/
  permissions.py           角色/权限点矩阵、require_site_permission(action) 依赖项
  iam.py                   S2-IAM 接口桩（X-Actor-Id / X-Actor-Roles）
  audit.py                 审计写入（规范化 JSON 哈希、IP 加盐哈希）
  models.py                11 张表（业务表 + 角色种子 + site_audit_log）
  routers/cms.py           编辑/审核/发布/回滚接口
  routers/admin.py         参观时段、线索重试、申请删除、隐私政策、审计查询
  seed.py                  角色与权限点种子（幂等）
migrations/versions/
  3099a1_site_audit_and_roles.py   建表 + 审计表 ACL（GRANT/REVOKE）+ 只追加触发器
docs/permission-matrix.md          权限矩阵 + 每个接口的权限对照表
tests/                             98 条用例（真库、真迁移、真权限）
scripts/bootstrap_db.py            建角色/建库/迁移/种子
scripts/http_demo.py               驱动全部关键路径，生成 evidence/http-transcript.txt
scripts/dump_evidence.py           生成 pg-version.txt / pg-ddl.sql / privileges.txt
scripts/verify_evidence.py         复核证据文件自洽
evidence/                          tests.txt、pg-version.txt、pg-ddl.sql、privileges.txt、http-transcript.txt
```

## 运行与测试

依赖 PostgreSQL 16（本仓库在 16.9 上验证）。所有连接串来自环境变量，仓库内
没有任何 DSN、口令或客户数据。

```bash
pip install -r requirements-dev.txt

# 1) 建角色、建库、跑迁移、写角色种子（需要一次超级用户连接）
export SITE_TEST_ADMIN_DSN='postgresql+psycopg://postgres@127.0.0.1:5432/postgres'
python scripts/bootstrap_db.py --admin-dsn "$SITE_TEST_ADMIN_DSN" --reset

# 2) 全量测试（测试自己会再 bootstrap 一次，使用独立数据库 site3099）
python -m pytest

# 3) 证据（可选；已随仓库提供）
python scripts/http_demo.py
python scripts/dump_evidence.py
python scripts/verify_evidence.py
```

`pytest` 末行应形如 `98 passed, 2 warnings in 20.1s`；完整输出见
`evidence/tests.txt`。测试默认连 `127.0.0.1:55471`，可用
`SITE_TEST_PG_HOST` / `SITE_TEST_PG_PORT` / `SITE_TEST_ADMIN_DSN` /
`SITE_TEST_APP_DSN` 覆盖，或用 `SITE_TEST_SKIP_BOOTSTRAP=1` 复用已建好的库。

## 环境变量

| 变量 | 必填 | 说明 |
| --- | --- | --- |
| `SITE_APP_DSN` | 是 | 应用账号连接串（运行期唯一使用的 DSN） |
| `SITE_ADMIN_DSN` | 迁移时 | 迁移属主连接串（只用于 Alembic） |
| `SITE_APP_DB_ROLE` | 否 | 应用数据库账号名，默认 `site3099_app`；迁移据此 GRANT/REVOKE |
| `SITE_ALLOW_SELF_REVIEW` | 否 | `true` 时允许提交人审核自己的版本（审计标 `self_review`），默认 `false` |
| `SITE_IP_HASH_SALT` | 否 | 审计 IP 哈希盐；生产必须显式注入 |
| `SITE_DEFAULT_ORG_ID` / `SITE_DEFAULT_SITE_ID` | 否 | 请求头缺省时的组织/站点 |
| `SITE_IAM_MODE` | 否 | 目前仅 `stub`（接口桩）；接真 IAM 后替换 |

## 验收对照

| 验收标准 | 实现 | 用例 |
| --- | --- | --- |
| 1. `site_editor` 调用 approve 返回 403 | 权限依赖项先于任何读写执行 | `tests/test_permissions_denied.py::test_editor_calling_approve_returns_403` |
| 2. 未开启 `SITE_ALLOW_SELF_REVIEW` 时自审 403 | 提交人 == 审核人时 403 `self_review_forbidden`；开启后放行并在审计标 `self_review=true` | `tests/test_self_review.py::test_admin_cannot_approve_own_submitted_version`、`::test_env_flag_allows_self_review_and_marks_the_audit_row` |
| 3. 每个后台写接口调用后审计新增 1 条 | 13 个写接口逐一参数化计数与字段断言 | `tests/test_audit_write_coverage.py::test_write_endpoint_appends_exactly_one_audit_row` |
| 4. 应用数据库账号 UPDATE `site_audit_log` 报权限错误 | 迁移 REVOKE `UPDATE/DELETE/TRUNCATE`，应用账号被拒于 ACL 层（SQLSTATE 42501） | `tests/test_audit_db_privileges.py::test_app_role_cannot_update_audit_log` |

## 设计要点

### 权限依赖项

所有后台接口（`/healthz` 除外）都以
`Depends(require_site_permission("<action>"))` 声明权限点；依赖项返回
`SitePrincipal`，端点只拿到已授权的主体。路由表与 `ENDPOINT_ACTIONS` 双向比对
（`tests/test_permission_matrix.py`）：新增接口不登记、登记了不存在的接口、
接口挂错权限点，三种情况都会失败。

### 审核回避

`site_page_version.submitted_by` 记录提交人。approve / reject 时若提交人 == 当前
操作人且版本处于 `submitted`，在写任何数据之前 403；`site_admin` 不例外。
`SITE_ALLOW_SELF_REVIEW=true` 是唯一例外，且例外本身留痕（`self_review=true`）。

### 只追加审计表

三层保证：

1. **应用层**：审计只经 `audit.record_audit()` 以 INSERT 写入，与业务写同事务；
   没有任何更新/删除审计的代码路径，也没有对应 HTTP 接口（405）。
2. **ACL 层**：迁移对应用账号显式 `GRANT SELECT, INSERT`、`REVOKE UPDATE, DELETE,
   TRUNCATE, REFERENCES, TRIGGER`，并 `REVOKE ALL ... FROM PUBLIC`；应用账号执行
   UPDATE 得到 `permission denied`（42501），而不是被应用"拦住"。
3. **触发器层**：`BEFORE UPDATE OR DELETE` 触发器对表属主也生效，任何改写历史的
   尝试报 `site_audit_log is append-only`。

审计行只存 `before_hash` / `after_hash`（规范化 JSON 的 SHA-256）与 `ip_hash`
（加盐），不复制正文与原始 IP。

### 状态机与并发

写路径统一 `SELECT ... FOR UPDATE` 锁页面/版本行再判定状态：草稿 → 审核中 →
通过/驳回 → 已发布，非法迁移 409；发布新版本时旧版本转 `superseded`，回滚把历史
版本重新置为 `published`。审计与业务在同一事务，回滚不会留下"写过但没发生"的审计。

## 与其他工单的对接点

- **S2-IAM（身份、角色与数据范围）**：本单以 `app/iam.py::resolve_principal` 为接口桩，
  身份来自请求头；接入时替换该函数为 S2-IAM 客户端调用（返回 actor_id、roles、
  org_id、site_id 四元组即可），权限点名称即 `app/permissions.py::PERMISSIONS` 的键，
  由 `app/seed.py` 写入 `site_role*` 表供 IAM 侧读取。`org_id`/`site_id` 已贯穿全部
  业务表与查询条件，数据范围可直接按此收敛。
- **官网前端 / 小程序**：接口契约见 `docs/permission-matrix.md` 与 `/openapi.json`；
  错误响应统一 `{"detail": {"code": ...}}`。
- **会员线索（CRM）**：线索重试只把 `site_lead.sync_status` 置回 `pending` 并累加
  `retry_count`，真正的同步由 S2-CRM 工单的消费者实现；本单不臆造对方表结构。

## 数据与保密

- 仓库内全部为虚构示例数据（虚构会员企业、虚构申请人），无真实个人信息或企业信息，
  不含客户名称。
- 审计只存哈希；配置与密钥只从环境变量读取；未引入任何向境外发送数据的第三方 SDK。
- 本单信息仅用于完成本单。

## 已知边界

- 不包含官网前端页面、小程序端、CRM 同步消费者、IAM 本体（S2-IAM 以接口桩先行）。
- 不包含对象存储对接：媒体接口登记 `storage_key` 元数据，实际上传由部署环境接入。
- 审计表未做分区/归档策略；数据量增长后可按 `created_at` 月分区，属后续工单。
