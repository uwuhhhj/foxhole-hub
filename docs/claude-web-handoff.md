# Claude Web 开发交接 · 管理、库存与需求

本次 Web 修改集中在 `apps/inventory/`。后端版本为 Alembic 018，契约见 [OpenAPI](../packages/contracts/openapi.json)。下表路径相对 `/api/v1`，现有 `api()` 已补前缀。所有登录态都应重新读取 `/auth/me`。请与 API 同版发布，旧页面只识别 admin，升级后会隐藏超级管理员入口。

## 1. 导航和权限

在 `ui.js` 集中定义角色名称、两级管理员判断和超级管理员判断。检查 `app.js`、`board.js`、`inventory.js` 和 `devices.js` 的直接比较、路由守卫、在线成员及错误提示。未识别角色不显示管理操作。不要按用户名判断权限。

| 操作 | member 普通成员 | admin 管理员 | super_admin 超级管理员 |
| --- | --- | --- | --- |
| 日常库存查询和上传、接单 | 沿用现有规则 | 是 | 是 |
| 仓库增删改、地点分类、公告、模板和手动任务维护 | 否 | 是 | 是 |
| 账号管理 | 仅个人设置 | 普通成员的关联、停用和恢复 | 全部账号及角色 |
| 管理操作记录 | 否 | 库存、仓库、地点及普通成员账号事件 | 全部 |

- 顶部「管理」收纳仓库管理、操作记录、账号管理。个人页移除这三个入口，保留个人设置和本人设备。普通成员保留日常仓库列表及详情入口，禁止通过直链进入管理页。仓库管理复用原列表时勿把日常列表一起设为管理员专用。
- 普通成员保留正常非公仓上传。公仓、暂停仓手动同步及建仓仍受原权限限制。公告沿用单条全站公告，两级管理员均可修改及撤下。成员仍可接取、完成、取消本人领取及撤销本人完成标记。
- 管理员看不到其他管理员的账号行。本人行只读。超级管理员可以管理其他超级管理员，禁止自行停用或降级。角色变化或停用立即使目标会话及设备授权失效。升级前的管理员要重新登录和授权同步设备。

## 2. 账号及操作记录接口

| 方法与路径 | 页面行为 |
| --- | --- |
| GET /auth/accounts | 返回 accounts、members。管理员的 accounts 只有本人及普通成员。成员名册不能用于推断未显示账号的绑定情况。 |
| PUT /auth/accounts/{username} | 提交 role、member_id、previous_role、previous_member_id、current_password。管理员更新成员关联时两个角色值都传 member。只给超级管理员显示三档角色选择。 |
| PUT /auth/accounts/{username}/status | 传 disabled、current_password，成功返回 204。密码为操作者本人密码。 |
| GET /devices?all=true | 管理员只见本人和普通成员设备。超级管理员可见全部。撤销设备遵循同一范围。 |
| GET /inventory/export | accounts 对管理员仅含普通成员，超级管理员可导出全部账号。不要标作可恢复的完整数据库备份。 |
| GET /inventory/events、/inventory/archive、/inventory/warehouses/{wid}/history、/inventory/warehouses/{wid}/changes | 仅两级管理员可请求。特别检查 inventory.js 详情加载，普通成员跳过 changes 并隐藏变动记录，仍加载库存。 |
| GET /auth/account-events?limit=100 | 新增账号记录。按 id 倒序，limit 为 1 至 500。下一页以最后一条的 id 作为 before_id 参数，不含边界。服务端先过滤再分页，返回数组。 |

建议操作记录页增加「账号」子视图，独立分页。示例为虚构数据。

```json
[{"id":42,"at":"2026-12-18T10:00:00Z","actor":"chief","target":"driver","action":"access:admin","previous_role":"member","target_role":"admin"}]
```

action 可为 enable、disable、rename、password、device:create、device:revoke 或 access:角色。access 事件两个角色相同表示保存关联设置，角色不同表示改权。旧事件角色字段可能为 null，仅超级管理员可见，不按当前角色倒推。管理员只会收到变更前后目标均为 member 的记录。

401 要求重新登录。403 admin_required 或 super_admin_required 表示权限不足，incorrect_password 提示核对本人密码。409 own_role 表示不能对自己执行该操作，account_conflict 或 version_conflict 要重新读取并核对，member_taken 提示关联已占用。不要自动重放写操作或保存密码。

## 3. 库存、装车及需求总览

- `board-data.js` 目前把中转和后勤映射到同一个 rear。请保留原始 tier，用它区分取货顺序。相同地点可有多个仓库，不增加唯一后勤限制。
- GET /inventory/summary 和新增趋势点只统计 active、paused 状态的前线、中转、后勤。GET /inventory/stock 仍提供全部正常及暂停仓明细，结合 /inventory/warehouses 的 location_id、tier 使用。现有「临时」地点及未识别标签按原页面 other 分类处理，和「其他」一样只供查询。不要把临时地点与临时需求模板混淆。
- 检查 recalc、countIn、haul、loading、sources、hub 及分仓导出。总量为前线、中转、后勤之和。其他仓库不抵扣生产缺口，不参与装车或生产取料。明细查询、记录和分仓明细保留。保留用户已有的排除仓库选择。
- 前线缺口取前线目标减前线现货，最低为零。先按中转可供量分配，余量从后勤补。建议同级沿用现有按物资存量排序。装箱与散件分别核对，不得重复分配。中转优先仅针对前线发运，保留已有生产回库规则。装车方案由 Web 计算，不新增发运写接口。
- `board.js` 将现有合计视图固定在左侧第一项并改名「总览」，进入需求页默认打开。保留点击查看构成，只读且不可拖动。切换具体模板后再按权限编辑。不要创建数据库模板或重复累加。

## 4. 联调验收

1. 三角色分别登录，核对入口、直链、账号范围、设备列表及操作记录。管理员不能提权或操作同级。超级管理员降级他人后，对方旧会话与设备失效。
2. 前线 100、中转 80、后勤 220、其他 300，总需求 500，前线目标 200，无在产订单。总库存 400，生产缺口 100，发运中转 80、后勤 20。增减其他库存不改变结果。将其他改为中转后总库存 700，前线缺口全部由中转补足。
3. 再测没有中转、中转足够、两类合计不足、同地点多仓及箱装散件混合。分配不得超过可用量，缺货时保留未满足数量。
4. 基础 100、启用模板 30、停用模板 50，总览显示 130，展开只含两个生效来源。各角色均不能直接编辑总览。
5. 保持战争天数模板、临时模板动态补货及后勤地点数量规则不变。一次性订单仍待讨论。
