# 安装、更新与库存维护

## 查找 API 报错

应用返回 4xx 或 5xx 时，响应头 X-Request-ID 是本次失败编号。管理员登录后可通过 GET /api/v1/admin/errors 查看当前进程最近的记录，重启会清空。记录分两类，各保留 200 条：expected 为假的是需要排查的报错，日志前缀为 api_failure；为真的是正常拒绝（401、409、429，以及本人密码填错和账号已停用），日志前缀为 api_rejected，级别为 INFO。容器仍在且日志尚未轮转时，可在服务器用 `docker logs --since 24h foxhole-hub-api 2>&1 | grep -F -- '替换为失败编号'` 查找。换容器前按需保留日志。

记录包含 UTC 时间、状态、方法和路由模板，未匹配时隐藏实际路径。未处理异常仅在容器日志补充异常类型和后端代码位置。无需提供请求正文、凭据或完整地址。未到达 API 的网络或代理故障没有此编号，可反馈发生时间和操作步骤。

## 部署边界

一个实例服务一个军团。默认根目录为 /opt/foxhole-hub。Web 与 API 分别监听 127.0.0.1:18101 和 127.0.0.1:18100。PostgreSQL 16 仅加入内部网络，持久卷为 foxhole-hub_pgdata。给同一主机上的第二个实例另外分配项目名、容器名、端口和目录。不要与其他站点共用数据库或清理整台主机上的 Docker 资源。

按 [README](../README.md) 将 deploy 下的四个运维文件安装到 runner 目录。示例使用 Bash。生产机只需保留 runner、.env、backups 和版本记录。首次 install 会生成随机数据库密码、下载正式镜像、建表、配置受限应用角色，并在空库提示创建超级管理员。中途退出可重新执行。已有账号的数据库不会再次创建管理员。

- 站点入口参考 [site.caddy](../deploy/site.caddy)，替换示例域名。已有代理请先备份，验证后只平滑重载本站规则。API 信任宿主代理提供的客户端地址，请保持回环绑定和可信的代理网络。
- 服务器 .env 仅允许部署账号读取。HUB_BRAND 是站名，HUB_REGIMENT 是军团简称。修改后执行 `bash runner/control.sh activate`。POSTGRES_PASSWORD 和 APP_PASSWORD 是各自独立的十六进制口令，已有数据库更改口令需要同步修改数据库角色。不要公开 .env、完整 Compose 展开配置、账号、旧业务数据或数据库备份。
- 自由注册启用。所有登录成员可以查看正常及暂停仓库、维护正常非公仓。公仓写入、状态操作、暂停仓库手动同步、地点编辑与删除、仓库改名或迁移地点、Excel 导出、全站操作记录和账号管理限管理员。地点备注和地图备注所有成员可写。物资优先级、需求模板、任务和公告限管理员维护，任务领取对所有成员开放，反馈所有成员可提交，管理员处理。注册填写的游戏名不自动绑定历史成员。管理员核实身份后可关联普通成员，只有超级管理员能调整角色。更改密码或角色会撤销相关账号的会话。

## 自动发布和更新

推送 main 后，GitHub Actions 通过测试、构建与启动检查后为当前提交发布 `build-<提交号>`。Release 包内只有同一次构建的两个 Linux amd64 镜像。PR 不发布。服务器通过 HTTPS 获取最新正式 Release，核对发布账号、标签、文件 SHA-256、镜像名称和版本。宿主机只执行本地安装的运维脚本。更新 runner 本身时请先审核仓库内的 deploy 差异，再按 README 复制四个文件。自行维护 Fork 时将 HUB_REPOSITORY 设置为自己的 OWNER/REPO，并在定时任务中使用同一值。

可在 /etc/cron.d/foxhole-hub 使用以下配置，文件由 root 持有，权限 0644。时间按主机时区。请先完成首次安装。

```cron
SHELL=/bin/bash
PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
*/5 * * * * root /bin/bash /opt/foxhole-hub/runner/control.sh update >> /opt/foxhole-hub/backups/update.log 2>&1
27 4 * * * root /bin/bash /opt/foxhole-hub/runner/control.sh daily > /opt/foxhole-hub/backups/daily.log 2>&1
```

后续维护以部署账号在服务器根目录执行。

```bash
cd /opt/foxhole-hub
bash runner/control.sh status
bash runner/control.sh update
bash runner/control.sh backup
curl -fsS http://127.0.0.1:18100/api/health
readlink current
```

版本相同时跳过下载。新版本使用项目锁串行处理，先校验镜像，备份数据库，再运行迁移和权限配置。Web 和 API 都健康后才更新 current。拉取或校验失败保留现有应用，健康检查失败尝试恢复上一版应用镜像。检查 backups/update.log 和服务状态，确认 HTTPS 首页、/api/health 和未登录访问库存的 401。

## 回退与备份

- `touch paused` 可暂停自动更新。`bash runner/control.sh rollback` 会暂停自动更新、备份并切到 previous 的应用镜像。确认问题解决后执行 `rm -- paused` 恢复自动拉取。镜像回退不修改数据库内容，迁移须兼容上一版本。破坏性结构变更需独立安排维护窗口和还原方案。
- daily 备份保留 14 天，升级及手动备份独立保存。定期检查备份、日志、磁盘空间并另存加密异机副本。pg_restore --list 校验归档目录，实际演练请在独立空库中使用 `pg_restore --exit-on-error --no-owner --no-acl`，核对账号、仓库、行序、数量和历史。不要直接清空生产库。
- 恢复生产前停止本项目写入、另存当前库并核对新增变更。确认恢复点后切换到验证过的库，重新配置应用角色并撤销旧会话。

## 旧数据迁移（可选）

新安装选择迁移时，先执行 `bash runner/control.sh prepare`，跳过 install 的管理员初始化。冻结旧站写入并导出最新账号和业务空间。通过受信通道把 UTF-8 JSON 对象以标准输入交给 `bash runner/control.sh import`，其中 accounts 为账号数组，spaces 为只包含目标空间的数组。默认事务内核对并回滚。确认来源和空库后以同一输入执行 `bash runner/control.sh import --commit`。核对账号、成员、角色、日志和逐仓库存后执行 `bash runner/control.sh update` 上线。自动更新不会重新导入旧快照。

本地演练仅使用可信隔离库。按 README 设置环境和建表后，从项目根目录执行 `& $py migration/legacy.py $externalSnapshotDirectory`。输入目录包含 logi_accounts.json 和唯一的 foxhole_spaces_<军团>.json。备份表单独封存。回滚后的数据库日志与 WAL 也可能包含业务信息。

账号保留 bcrypt 哈希，旧管理员映射为超级管理员，普通成员保持原角色，按成员编号或游戏名唯一匹配，冲突保持未绑定，不迁移旧会话。地点、仓库与成员保留 ID，库存保留分组、原始行序、同名行、零值和备注。旧空间归档保留在 legacy_imports，管理员可查看只读历史。

## 库存语义

地区、城镇和设施共同标识地点。同一地点仓库名忽略大小写，归档保留身份，永久删除释放名称。暂停参与统计，归档和删除退出统计。恢复进入暂停。重新同步保留 ID、备注和状态。

提交完整快照时需要带时区的采集时间和最新版本号。拒绝早于旧记录、同一时间不同内容和超过两分钟的未来时间。相同时间相同内容的重试不会重复写事件。整仓为零需确认。简表缺行保留原值，分组不确定时请核对完整原文。旧 refreshedAt 只用于历史时间比较。

## 建筑部件拆分

Construction Parts（FortConstructionPart）和 Structure Parts（FortStructurePart）是大型建筑的第一件和第二件。旧“建筑部件”无法仅凭名称分配，部署新版客户端和 API 后先对照游戏记录核对。旧行仍有数量时，导入两种新物品会被拒绝以免重复计数。核对后清零旧行，重新采集并用较新的时间提交完整库存。

## 015–016 仓库删除与导入

升级前备份数据库并核对 `SELECT id, location_id, name FROM warehouses WHERE status='deleted'` 的结果。升级会永久移除这些仓库，保留 events 原有编号和快照。降级不会重建仓库，恢复数据需要升级前的备份。归档仍能恢复。历史导入中明确标记删除的条目只留在 legacy_imports。

先暂停写入和桌面同步，升级数据库，执行 scripts/grants.py 刷新应用角色的删除权限和迁移基线读取权限，再同步更新 API 和网页。仅管理员能建仓。游戏无时区表头和同步工具带 Z 的时间统一按 UTC 处理。更新后请刷新页面并升级桌面工具，停止使用旧版本生成的时间。不要批量平移既有采集时间，存档和手工输入的时间可能已经正确。

## 018 三级权限与供需统计

先确认旧库有启用中的管理员并备份。非空库缺少有效管理员时迁移会停止，须先核实旧库账号。空库使用 scripts/init_admin.py 创建首位超级管理员，旧站导入必须包含管理员。更新 runner/control.sh 后再切换，旧版脚本只检查 admin。按 [Web 交接说明](claude-web-handoff.md) 协调 API、页面和同步客户端发布。

018 只在升级时将旧 admin 转为 super_admin，保留密码哈希、关联和启停状态，撤销这些账号的会话及同步设备授权。升级后重新登录并为客户端签发设备令牌。后续新授予的 admin 不会在重复部署时升级。普通管理员只管理普通成员，超级管理员才可调整角色。不要用直接改库代替权限接口。

总库存和后续趋势只计正常及暂停的前线、中转和后勤，迁移按需追加新基线，不改历史点。核对切换前后总量差异与排除仓库明细。回退时暂停写入，恢复已验证的升级前备份及匹配的 API、Web 和运维脚本。旧版 admin 权限更高，不能只回退镜像。
