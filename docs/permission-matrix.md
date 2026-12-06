# 权限矩阵 — 官网后台（S4-SITE-037）

本文件是三个后台角色、权限点与每个后台接口的对照表，也是 IAM（S2-IAM）侧的
授权配置依据。代码内矩阵在 `app/permissions.py::PERMISSIONS`，每个接口的必需
权限点在同文件的 `ENDPOINT_ACTIONS`；种子由 `app/seed.py` 写入
`site_role` / `site_permission` / `site_role_permission`，测试
`tests/test_permission_matrix.py::test_seeded_matrix_equals_code_matrix` 保证
种子与代码矩阵一致。

## 1. 角色

| 角色 | 定位 | 权限点 |
| --- | --- | --- |
| `site_editor` | 内容编辑：写草稿、传素材、提交审核 | `site.page.read`、`site.page.create`、`site.page.edit`、`site.media.upload`、`site.page.submit_review` |
| `site_reviewer` | 内容审核：通过/驳回、发布、回滚 | `site.page.read`、`site.page.approve`、`site.page.reject`、`site.page.publish`、`site.page.rollback` |
| `site_admin` | 官网管理员：编辑 + 审核全部，另含配置、重试、删除申请、隐私政策发布 | 全部 14 个权限点（编辑 5 + 审核 5 + 管理 4；读权限已含在编辑/审核内） |

角色是叠加的：一个人同时持有 `site_editor` 与 `site_reviewer` 时，两种操作都允许；
「不能审核自己提交的同一版本」这条回避规则与角色无关，对 `site_admin` 同样生效。

## 2. 权限点清单

| 权限点 | 说明 | 允许角色 |
| --- | --- | --- |
| `site.page.read` | 查看官网页面与其版本 | editor / reviewer / admin |
| `site.page.create` | 新建草稿页面 | editor / admin |
| `site.page.edit` | 编辑草稿或已驳回版本；从已发布页开新草稿版本 | editor / admin |
| `site.media.upload` | 上传媒体素材（元数据登记） | editor / admin |
| `site.page.submit_review` | 提交当前版本进入审核 | editor / admin |
| `site.page.approve` | 审核通过版本 | reviewer / admin |
| `site.page.reject` | 审核驳回版本 | reviewer / admin |
| `site.page.publish` | 发布已通过版本 | reviewer / admin |
| `site.page.rollback` | 回滚到历史版本 | reviewer / admin |
| `site.visit_slot.configure` | 配置参观时段 | admin |
| `site.lead.retry` | 重试线索同步 | admin |
| `site.application.delete` | 删除入会申请（软删） | admin |
| `site.privacy_policy.publish` | 发布隐私政策版本 | admin |
| `site.audit.read` | 查看操作审计流水 | admin |

## 3. 每个接口的权限对照

所有后台接口（`/healthz` 除外）都通过依赖项
`require_site_permission(action)` 校验：调用者缺少权限点时返回 **403**，
`detail.code = "permission_denied"`，并回带 `required_roles` 与 `actor_roles`。
读接口同样走权限依赖，不是"登录即可读"。

| 方法 | 路径 | 权限点 | 允许角色 | 越权时 |
| --- | --- | --- | --- | --- |
| POST | `/api/v1/site/pages` | `site.page.create` | editor / admin | 403 permission_denied |
| GET | `/api/v1/site/pages/{page_id}` | `site.page.read` | editor / reviewer / admin | 403 / 跨租户 404 |
| PATCH | `/api/v1/site/pages/{page_id}` | `site.page.edit` | editor / admin | 403 |
| POST | `/api/v1/site/pages/{page_id}/versions` | `site.page.edit` | editor / admin | 403 |
| POST | `/api/v1/site/media` | `site.media.upload` | editor / admin | 403 |
| POST | `/api/v1/site/pages/{page_id}/submit-review` | `site.page.submit_review` | editor / admin | 403 |
| POST | `/api/v1/site/pages/{page_id}/versions/{version_no}/approve` | `site.page.approve` | reviewer / admin | 403 |
| POST | `/api/v1/site/pages/{page_id}/versions/{version_no}/reject` | `site.page.reject` | reviewer / admin | 403 |
| POST | `/api/v1/site/pages/{page_id}/publish` | `site.page.publish` | reviewer / admin | 403 |
| POST | `/api/v1/site/pages/{page_id}/rollback` | `site.page.rollback` | reviewer / admin | 403 |
| PUT | `/api/v1/site/visit-slots/{slot_id}` | `site.visit_slot.configure` | admin | 403 |
| POST | `/api/v1/site/leads/{lead_id}/retry` | `site.lead.retry` | admin | 403 |
| POST | `/api/v1/site/applications/{application_id}/delete` | `site.application.delete` | admin | 403 |
| POST | `/api/v1/site/privacy-policies` | `site.privacy_policy.publish` | admin | 403 |
| GET | `/api/v1/site/audit-logs` | `site.audit.read` | admin | 403 |

审计表没有写接口：`/api/v1/site/audit-logs` 只注册了 GET，POST/PUT/PATCH/DELETE
一律 405（`tests/test_workflow.py::test_audit_log_api_is_read_only_and_filterable`）。

## 4. 审核回避（自审）

- 规则：`site_page_version.submitted_by == 当前 actor` 且该版本处于 `submitted`
  状态时，approve / reject 返回 **403**，`detail.code = "self_review_forbidden"`；
  拒绝发生在写任何业务数据或审计记录之前，页面状态保持 `in_review`。
- 例外：环境变量 `SITE_ALLOW_SELF_REVIEW=true`（`1/true/yes/on` 均可）时放行，
  并在该条 `site_audit_log.self_review` 写 `true`，便于事后抽查"一人内容团队"期间的
  自审记录。默认（未设置或 `false/0/off/空`）一律拒绝。
- 该开关按请求读取，改环境变量后无需改代码；测试覆盖两种取值。

## 5. 身份来源（S2-IAM 接口桩）

当前以请求头模拟 S2-IAM 返回的身份，替换 `app/iam.py::resolve_principal` 即可接真模块：

| 请求头 | 必填 | 含义 |
| --- | --- | --- |
| `X-Actor-Id` | 是 | 操作人 UUID；缺失 401 `authentication_required`，格式错 401 `invalid_actor` |
| `X-Actor-Roles` | 是 | 逗号分隔的 `site_editor` / `site_reviewer` / `site_admin`；缺失 403 `role_required`，未知角色 403 `unknown_role` |
| `X-Org-Id` | 否 | 组织 ID，缺省读 `SITE_DEFAULT_ORG_ID` |
| `X-Site-Id` | 否 | 站点 ID，缺省读 `SITE_DEFAULT_SITE_ID` |
| `X-Forwarded-For` | 否 | 客户端 IP；审计只存加盐哈希，不存原值 |

## 6. 审计写入约定

- 每个后台写接口在**同一事务**内写 1 条 `site_audit_log`；写失败回滚则不留审计，
  403/409 拒绝也不留（拒绝不是写操作）。参数化用例
  `tests/test_audit_write_coverage.py` 覆盖全部 13 个写接口，逐一断言"新增恰好 1 条"。
- 字段：`actor_id`、`action`、`target_type`、`target_id`、`before_hash`、`after_hash`
  （规范化 JSON 的 SHA-256）、`ip_hash`（`SITE_IP_HASH_SALT` 加盐 SHA-256）、
  `self_review`、`detail`、`created_at`；另遵守平台统一列 `org_id`/`site_id`/`id`。
- 只追加：迁移中把 `site_audit_log` 的 `UPDATE/DELETE/TRUNCATE` 从应用账号
  （默认 `site3099_app`）显式 REVOKE，另加 `BEFORE UPDATE OR DELETE` 触发器，
  连表属主也改不了历史（触发器报 `append-only`）。
