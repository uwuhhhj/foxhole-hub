# Foxhole Hub

单军团自托管的 Foxhole 后勤工具。支持仓库维护、游戏文本导入、库存汇总、操作记录与账号管理。每个实例使用自己的品牌、成员和 PostgreSQL 数据库。

[下载最新构建](https://github.com/uwuhhhj/foxhole-hub/releases/latest) · [自动构建](https://github.com/uwuhhhj/foxhole-hub/actions/workflows/check.yml) · [MIT 许可证](LICENSE)

## 快速安装

预构建包适用于 Linux amd64。服务器需要 Docker、Compose、Python 3.11 以上版本、curl、OpenSSL 和 flock。首次安装在服务器上从项目根目录执行，按提示创建首位管理员。

```bash
sudo install -d -m 700 /opt/foxhole-hub/runner
sudo install -m 600 deploy/{control.sh,fetch.py,compose.yaml,site.caddy} /opt/foxhole-hub/runner/
sudo bash /opt/foxhole-hub/runner/control.sh install
```

脚本下载 GitHub Actions 构建的 Web 和 API 镜像，自动生成数据库密码并建表。在 [Caddy 配置示例](deploy/site.caddy) 中换成自己的域名，通过同一站点转发网页和 /api/。公开访问前请确认自由注册及库存权限符合军团需求。品牌、定时拉取、旧数据迁移、备份和回滚见[运维手册](docs/operations.md)。

| 入口 | 内容 |
| --- | --- |
| [联调说明](CLAUDE.md) | Web 前端职责、请求顺序、冲突与错误 |
| [接口契约](packages/contracts/openapi.json) | FastAPI 生成，客户端可直接导入 |
| [业务与迁移](docs/operations.md) | 权限、迁移、发布、备份和恢复 |
| [开发约定](AGENTS.md) | 模块边界与验证命令 |
| [游戏数据](packages/game-data/README.md) | 物品、别名、分类、地区、配方、同步映射与图标，网页从 /game/ 读取 |
| [存档同步客户端](apps/sync-client/README.md) | Windows 桌面工具，读取本机存档后用设备令牌经接口同步仓库 |

## 本地启动

使用 Python 3.14 和独立 PostgreSQL 16。以下 PowerShell 命令从根目录运行。DATABASE_URL 取自本地凭据管理，格式为 `postgresql+psycopg://USER:PASSWORD@HOST:PORT/DB`，密码特殊字符需 URL 编码。不要连接生产库。

```powershell
python -m venv .venv
$py = ".venv/Scripts/python.exe"
& $py -m pip install -r requirements.txt
$env:PYTHONPATH = "services/api"
& $py -m alembic upgrade head
& $py -m uvicorn scripts.serve:app --host 127.0.0.1 --port 18100
```

浏览器打开 http://127.0.0.1:18100/ 。本地交互文档位于 /docs，健康检查为 GET /api/health。全新开发库可在首次注册前执行 `& $py scripts/init_admin.py` 创建管理员。只启动 API 时可改用 hub.main:app。

## 验证

TEST_DATABASE_URL 指向独立测试库，格式同上，不带查询参数。测试使用随机独立 schema 并在结束后清理。

```powershell
& $py scripts/export.py
& $py -m ruff check services tests database scripts migration deploy
& $py -m pytest -q
```

## 库存操作

1. 原有账号使用原用户名和密码登录。新用户注册后填写的游戏名称不自动占用旧成员编号，管理员可核实后关联。点右上角账号可改密、退出。
2. 仓库页按地图和地点分组，可按地点标签筛选，所有成员可写地点备注和地图备注。切换到「搜物品」可在全部仓库中查找物品，点击结果跳到对应仓库。选择仓库后可搜索物品、显示零库存、编辑数量、修改备注或导出 CSV。新仓库使用「新建仓库」。管理员可编辑或删除空地点，修改仓库名称、类型和所属地点，并筛选已归档和已删除的仓库。
3. 在「导入库存」粘贴一个仓库的游戏文本，或选 UTF-8 文本文件。多个仓库使用「批量导入」，每段以游戏表头开始，逐仓核对采集时间后分别保存，失败的仓库保留在列表中。简表每行填「物品名,数量」，空行分组。核对仓库、差异和本地采集时间后确认。没有提供的行保持原值，清零请显式填 0。遇到旧版本冲突先保留输入，再核对最新内容。
4. 「总览」显示公告、关键库存指标、最近更新的仓库和在线成员。「汇总」可按地图、标签和仓库筛选，点物品名看趋势，管理员可设置物资优先级。「载具」统计战斗与非战斗载具的箱装和散装。「核对」按核对表计算缺口。「生产」是生产计算器，可对照仓库现有材料。「反馈」提交 BUG 与建议。
5. 「库存汇总」统计正常和暂停仓库。仓库页和汇总页可导出 CSV，管理员可导出按仓库分表的 Excel。管理员在「操作记录」查看全站新版操作和旧站档案。

## 生产更新

推送到 main 后，GitHub Actions 会测试、构建并将同一提交的两个镜像一起发布到 Releases。PR 只运行检查。服务器可按[运维手册](docs/operations.md)设置自动更新，也可以手动执行 `sudo bash /opt/foxhole-hub/runner/control.sh update`。服务器无需保存 GitHub 凭据。

维护者可快速发布：在 main 上提交后从根目录执行 `bash deploy/quick.sh`。脚本先做本地检查和测试，推送 GitHub，再把该提交的源码经 SSH 交给服务器，用层缓存构建镜像并按同样流程备份、迁移和切换。目标主机写在本机 `.local/deploy-target`，不入库。随后 GitHub 发布的同一提交会被自动更新视为已是最新。

库存界面位于 apps/inventory，桌面存档同步客户端位于 apps/sync-client。战局与生产需求仍在后续范围。提交问题或贡献代码时请使用虚构数据，避免附上账号、存档、真实仓库信息或密钥。
