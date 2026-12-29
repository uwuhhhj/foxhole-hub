# Web 联调交接

Claude 负责 apps/web 的视觉与实现。现有库存客户端独立位于 apps/inventory，可参考请求顺序和操作流程。后端、数据库和接口生成由 Codex 维护。以 packages/contracts/openapi.json 为准。不要复制旧站 SDK、配置或账号数据。替换时同时更新 deploy/web.Dockerfile、.dockerignore 与自动构建检查，确保网页入口与健康检查对应。

## 首次联调

开发服务器将 /api 代理到本机 18100 端口。生产使用同源相对路径。静态资源从本站加载，禁止行内脚本和行内样式。以下路径以 /api/v1 为前缀。

1. POST /auth/register 提交 username、password、game_name 及可选 qq（5 至 12 位数字）。新账号角色为 guest（访客）。游戏名在未删除的账号间唯一（忽略大小写和首尾空格），注册或改名重复返回 409 game_name_taken。成功后调用 POST /auth/login。登录返回 token 和 profile（username、role、game_name、member_id、qq）。请求头使用 Authorization Bearer 方案。会话有效期 12 小时。GET /auth/me 可恢复身份。权限取 role。访客只能调用 GET/PATCH /auth/me、POST /auth/logout 和 POST /auth/password，其余接口返回 403 guest_pending；网页对访客只显示等待审核页，并约 30 秒确认一次。POST /auth/logout 使当前令牌失效。
2. GET /inventory/warehouses 返回正常及暂停仓库。管理员可追加 ?include_inactive=true。GET /inventory/warehouses/{wid} 返回分组明细，行可能同名，使用分组及行序渲染。GET /inventory/summary 按原名和分组汇总。
3. POST /inventory/warehouses 使用 [虚构示例](packages/contracts/examples/warehouse.json)。PUT /inventory/warehouses/{wid}/snapshot 只传 version、observed_at、complete、sections 及可选 confirm_empty。仅支持完整快照，时间必须有时区。不可用上传时间冒充采集时间。
4. 管理员 POST /inventory/warehouses/{wid}/actions 传 version 和 action。可用 pause、resume、archive、delete、restore。恢复进入 paused，仍参与统计。管理员可用 POST /inventory/warehouses/{wid}/resync 手动更新正常或暂停仓库，保留状态。GET /inventory/warehouses/{wid}/history 返回最近 100 次事件。
5. 401 重新登录，403 提示权限不足，409 保留编辑内容并重新读取详情，不自动覆盖。422 的 detail 可能为错误码或字段数组。confirm_zero_inventory 需要用户明确确认整仓清零。

## 生产接口补充

- GET /site 匿名返回 brand 和 regiment。GET /api/health 验证数据库连接。令牌只放在内存或本标签页的 sessionStorage，退出时清除。
- POST /auth/password 提交 current_password 和 new_password，成功 204，所有设备重新登录。新密码至少 8 字符、最多 72 字节。登录兼容旧 bcrypt。429 按 Retry-After 等待。
- 管理员 GET /auth/accounts 获取账号（访客在前）。PUT /auth/accounts/{username} 提交当前管理员密码 current_password、role 及 previous_role，角色不变则不做改动。管理员只能在 guest 与 member 之间调整。成员编号 member_id 由服务器分配：改为 guest 以外的角色且还没有编号时，按已有编号的前缀和最大序号新发一个（如 CIA-038）；编号随账号保留，改回 guest 不收回，不能手动关联或更换。显示名一律用 game_name，members 表只保留旧站名册和已发出的编号。guest 改为 member 保留会话，其余角色变化会撤销目标账号的会话。禁止取消自己的管理员权限。超级管理员 PUT /auth/accounts/{username}/profile 提交 qq 修改任何人的 QQ。他人的 QQ 只有超级管理员能看全，其余管理员在账号列表、改权结果和导出里只拿到首尾各两位（如 23******51）。管理员 DELETE /auth/accounts/{username} 提交 current_password 删除已停用的账号（否则 409 account_active），范围同停用、不能删自己；只标记 deleted_at，账号从列表和导出中消失、不能恢复或登录，记录里仍显示原游戏名，编号不再分配，用户名释放后可重新注册为新访客。
- POST /inventory/parse 仅解析单仓。新仓传 text、access，已有仓增加 warehouse_id、version。header.local_time 为无时区的游戏本地时间，需由用户核对后转为有时区的 observed_at。返回完整 sections 和 supplied、retained、added、changed。展示表头与目标的差异，明确确认后再用原版本号提交创建、快照或重新同步。简表缺行保留，零值显式写入。同名行数量不一致返回 ambiguous_rows。一次不要提交多个仓库。
- 创建仓库可带 note。PATCH /inventory/warehouses/{wid}/note 只传 note、version。写入会递增仓库版本，保留采集时间。
- GET /inventory/locations 返回地点、标签 tier、地点备注、version 及仓库计数。管理员 PUT /inventory/locations/{lid} 提交 region、town、structure、tier、version；DELETE /inventory/locations/{lid}?version= 只删除没有任何仓库记录的地点，否则 409 location_in_use。所有成员可 PATCH /inventory/locations/{lid}/note 提交 note、version。地点标签 tier 只能是 前线、中转、后勤、其他 四选一，新建仓库可带 tier，仅在新建地点时生效，默认「其他」；旧的「临时」及自定义标签已由迁移 025 改为「其他」。
- 设施名以游戏中文界面为准，StorageFacility 是「储备站」，不是「仓库」。粘贴文本、同步工具和地点记录都用这个名称；旧同步工具发来的「仓库」由 regions.py 归一为「储备站」，迁移 027 已合并旧地点。对照表在 scripts/import_game_data.py 的 STRUCTURES。
- GET /inventory/map-notes 返回地图备注。PUT /inventory/map-notes/{region} 提交 note、version，新建用 version 0，备注留空即删除并返回 null。
- 管理员 PATCH /inventory/warehouses/{wid} 提交 version、name、access、location_id，修改名称、类型或所属地点，库存不变。
- GET /inventory/stock 返回正常及暂停仓库的逐行库存，含 warehouse_id、section、row，默认省略零值，?include_zero=true 包含零值。用于全库搜索与导出。
- POST /inventory/parse/batch 只传 text，按表头切分多仓并按地区、城镇、设施、仓库名匹配。每项返回 header、warehouse_id、version、status、access 及 preview 或 error，单段错误不影响其他段。提交仍逐仓调用创建、快照或重新同步，每仓单独核对采集时间。
- GET /inventory/events?limit= 返回全站仓库与地点的最近操作，新的在前，所有成员可见。
- GET /inventory/warehouses/{wid}/changes 返回最近一次库存写入的登记人、时间和逐物品数量变化。
- PATCH /auth/me 只提交要改的 game_name、qq（null 清除），成员编号不变。管理员 GET /inventory/export 下载业务 JSON 备份，不含凭据。
- 网页导入在前端按游戏数据校验物品名和单仓数量上限（规则同旧站），普通成员需修正后才能提交，管理员核对后可强制导入。
- 物品键统一用 item_key：去掉一个箱装后缀、修剪、小写、折叠弯引号，与 game-data 的 normItemName 及前端 ui.js 的 itemKey 一致。
- GET /inventory/priorities 返回物资优先级，管理员 PUT /inventory/priorities/{item} 提交 level 0 至 3，0 为取消。
- GET /inventory/templates 返回核对表（网页已不再使用，接口保留）；管理员 POST 创建，PUT /inventory/templates/{tid} 带 version 修改，DELETE ?version= 软删除。核对在前端按 item_key 合计。
- GET /inventory/trends?item=&days= 返回新版全团总量阶梯曲线 points 与旧站同名曲线 legacy，二者分开展示。仓库写入时同一事务记录变化。
- GET /inventory/demand 返回需求模板，基础（base）必选且排最前。items 每项为 item（game-data 物品 id，未收录的用原名）、need、front、prio。合计 = 基础 + enabled 的模板。管理员 POST 创建，PUT /inventory/demand/{lid} 带 version 修改，DELETE ?version= 软删除；基础不能停用或删除（409 base_required）。基础的优先级存于 /inventory/priorities，其余模板存于自身 prio。
- 新建需求模板默认 schedule.kind 为 temporary，创建或从其他类型切入时起算 3 天。网页用 1 至 42 天的滑条选择从现在起的天数。expires_at 为到期时间，expired 为真时仍保留模板。长期模板（含原手动模板）为 permanent，基础模板的 schedule 为 null。临时模板可同时提交 schedule 和带时区的 expires_at 指定未来到期时间。更新时省略 schedule 保留原规则。
- 战局模板传 `{"schedule":{"kind":"war","after_day":2,"before_day":5}}`，上下限至少提供一项，均不含边界。war_day 从开战第 1 天起每 24 小时递增。短暂断网时沿用最近 15 分钟内取得的开战时间，战争结束或无有效缓存且请求失败时返回 null。enabled 为服务端计算的生效状态，战局模板和已过期模板禁用手动勾选。
- 管理员 PUT /inventory/demand/order 按目标顺序传全部非基础模板的 [{id,version}]。成功返回 204，重新获取列表和版本。
- GET /tasks 返回管理员任务，POST 提交标题 text、内容 body、level 1 至 3 和可选的并列地图标记 marks（数组，最多 10 个；每个含 hex、points 和可选说明 label（≤30 字），坐标 0 到 1，次序即编号，每个最多 20 个点；旧的单个 mark 已迁移为一项），PUT /tasks/{id} 带 version 修改，DELETE /tasks/{id} 撤下。GET /tasks/claims 返回领取及完成标记，含 done、当前阶段剩余 seconds 和完成标记的保留时长 keeps。所有成员可 POST key、claimed 领取或取消，领取时附 items（物品的全部名称），done=true 直接标记完成。领取 60 分钟没取消自动算完成；完成标记大工厂保留 24 小时、其余 60 分钟，精炼（key 以「精炼厂:」开头，每种材料只有一个）没有完成标记，到时直接结束；相关物品的库存总量变化后作废。完成只在任务页临时减去需求，不改库存和其他页面；管理员可撤销别人的完成。
- GET /notice 返回公告或 null（网页已不再使用，接口保留），管理员 PUT /notice 提交 text、version，新建用 0，留空撤下。
- GET /guides/{key} 返回固定说明或 null，key 为 frontline（改装厂）或 source（没有配方的物资从哪里来）。管理员 PUT 提交 text、version 和可选 marks（格式同任务），内容和标记都为空即撤下。显示在任务页对应任务上，领取后也出现在「怎么做」。
- GET /maps/{hex}/structures 返回地区图上的海港、储备站、工厂、大规模生产工厂和精炼厂，hex 为官方代号（如 TerminusHex），坐标 0 到 1，原点在左上角。数据由服务器从官方 War API 的 Live-1 读取（HUB_WAR_API 可改），缓存 10 分钟，读取失败返回旧数据并标记 stale。底图和图标由 scripts/import_maps.py 写入 packages/game-data/maps，许可 CC BY-NC 4.0，弹窗须保留来源说明。
- 表头坐标经 /inventory/parse 的 header.position 返回，创建、快照和重新同步可带 position（x、y）更新地点位置；仅在表头与目标是同一地点时传。地点改名后坐标清空。
- GET /aims 返回 12 小时内各成员写的炮击距离（米）和方位角（度，正北为 0），含 id、mine、version 和服务器算出的 age 秒数。PUT /aims/me 提交 distance、azimuth、note，每人一条，重写即覆盖；DELETE /aims/me 撤下。网页在「炮击」页和置顶小窗里约 2 秒读取一次。
- GET/POST /feedback 查看和提交反馈；管理员 PATCH /feedback/{id} 改 status；管理员或作者 DELETE 软删除。
- POST /presence 为心跳，前台页面约 30 秒一次，返回 75 秒内在线成员。
- 管理员 GET /admin/errors 返回当前 API 进程的失败记录（request_id、at、method、route、status、expected），最新在前，重启清空。expected 为真是正常拒绝（401、409、429、密码填错、账号停用），网页默认不显示；为假才是需要排查的报错。两类各保留 200 条。
- 管理员 GET /inventory/archive 返回旧站只读的 logs 和 series。每条曲线的 n 是名称，p 为原始数组，每点依次为毫秒时间戳、历史数量、旧版预留值。不要把旧曲线同新版分组统计直接相加。新操作查各仓 /history。

游戏静态数据位于 packages/game-data，由 scripts/import_game_data.py 从旧工程生成，网页镜像发布到 /game/。网页用 /game/normalize.js 与 /game/aliases.json 归一物品名并查图标，加载失败时照常显示。

桌面存档同步工具位于 apps/sync-client，由 .github/workflows/sync-client.yml 在 Windows 上构建并上传到预发布版本 sync-client（不影响服务器取最新版本）。POST /devices 返回只显示一次的 fhd_ 设备令牌，GET /devices（管理员可 ?all=true）、DELETE /devices/{id} 撤销。设备令牌只能用于 /auth/me、解析和仓库读写，其余接口返回 403 device_not_allowed。网页在「个人账号 → 同步工具与设备」管理。

- GET /inventory/item-custom 返回物品自定义；管理员 PUT 提交 original、name、可选 icon_png（PNG base64，≤64KB）或 clear_icon，名称和图标都为空即删除。图标由 /inventory/item-icons/{md5}.png 公开读取。
- 管理员 PUT /auth/accounts/{username}/status 提交 disabled、current_password 停用或启用账号，停用立即撤销会话和设备；登录返回 403 account_disabled。GET /auth/accounts 含 last_login、disabled。

- 管理员 POST /bot/tokens 提交 name，返回只显示一次的 fhb_ 机器人令牌（最多 10 个）；GET /bot/tokens 列出，DELETE /bot/tokens/{id} 撤销。机器人令牌只能调用 GET /bot/logistics，不随账号失效。网页会话也可读取该接口。
- GET /bot/logistics 返回服务端按 board-data.js 的 recalc 规则算出的 make（缺货待造）和 ship（待运前线，先中转后后勤），含中文名、图标路径 icon（相对站点根）、单位、优先级和 digest（数量变化才变）。改看板算法时同步修改 services/api/hub/bot.py。AstrBot 插件位于 apps/astrbot-plugin，不进网页镜像。

- CASE 见 [docs/case.md](docs/case.md)。GET /case 返回 host 和 login（是否已开启）；POST /case/login/check 提交 code，返回 name、browser、system、country、asked_seconds_ago 供本人核对；核对后 POST /case/login 提交同一 code 确认，身份只取当前会话，成功 204。每个账号 10 分钟内最多填错 10 次，超过返回 429 case_too_many_codes。资格或游戏名变化时把账号 id 放入 auth.py 的 roster_changes（须在事务提交后），后台立即移除失去资格的人并同步。管理员 GET /case/status、GET /case/preview（只读核对）、POST /case/sync、POST /case/init 提交 expected（须等于刚核对的合格人数）。拦截阈值照搬原项目，不要放宽或增加放行开关。环境、组名、写入开关和密钥只从环境变量读取。

置顶小窗由 apps/inventory/pinned.js 用文档画中画打开，mini.js 为需求单与挑选，aim.js 为炮击；小窗的样式也只能来自 style.css 和 board.css。

网页页面为任务、库存、需求、制造、运输，由 apps/inventory/board.js 渲染，数据与算法在 board-data.js，样式在 board.css（根元素类 hub）。其余页面与弹窗使用 style.css，两份样式的类名不要重复。地点标签「前线」归前线仓库，「后勤」「中转」归后勤仓库，其余归其他仓库。
