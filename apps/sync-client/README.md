# Foxhole Hub 存档同步客户端

读取本机 Foxhole 存档里 pin 过的仓库，生成与游戏内「复制到剪贴板」同格式的库存文本，并通过站点的 HTTPS 接口写入仓库。客户端不连接数据库，只使用设备令牌调用 `/api/v1` 接口。

## 使用

1. 登录网站，在「设备」中授权一台新设备（接口为 `POST /api/v1/devices`），复制只显示一次的令牌（`fhd_` 开头）。
2. 打开客户端，填写站点地址（例如 `https://example.com`）和设备令牌，点「保存」再点「测试连接」。
3. 存档目录默认自动查找 `%LOCALAPPDATA%\Foxhole\Saved\SaveGames\*_MapData.sav`，也可以手动选择目录。
4. 点「立即同步」，或勾选「自动同步」。自动同步按设定的间隔检查存档文件的修改时间和大小，有变化才上传。
5. 不想自动写入时，选中仓库后点「复制选中文本」，再到网站「批量导入」粘贴核对。

列表为空时，请在游戏地图上 pin 住仓库，并打开一次它的库存界面，再点「刷新存档」。

## 同步规则

- 每个仓库按游戏模板输出全部 460 种物品（含 0），分 5 段；模板没有覆盖的有货物品补在最后一段。
- 表头为 `区域 - 城镇 - 建筑[ - 库存名] - 权限 - X: .. Y: ..,本地时间`。城镇按坐标反查最近的城镇名。存档只能读出是否储备库存：命名库存记为 Reserve，未命名库存记为 Public。
- 先调用 `POST /inventory/parse/batch` 解析并匹配已有仓库，再逐仓新建、提交快照，暂停的仓库由管理员走重新同步。一次请求只写一个仓库，使用解析返回的版本号。
- 采集时间取存档记录的 `LastUpdated`（UTC），不用上传时间。没有采集时间的仓库跳过。
- 公共仓库默认跳过；勾选「同步公共仓库」后也只有管理员账号会上传。
- 全零的仓库不上传，也不会自动确认整仓清零，需要清零请在网页操作。
- 409 冲突时重新解析一次再试，仍失败就跳过并在日志里说明。站点已有同一时间或更新的数据时视为无需上传。401 表示令牌被撤销、改密或改角色，客户端停止自动同步，需要重新授权。429 按 Retry-After 等待。
- 已上传仓库的指纹记在本机，存档内容和采集时间都没变时不重复上传。「全部重传」会忽略指纹。

## 配置文件

保存在 `%APPDATA%\FoxholeHub\`，不放在程序目录，也不要提交到仓库：

| 文件 | 内容 |
| --- | --- |
| `config.json` | 站点地址、设备令牌、存档目录、检查间隔、自动同步和公共仓库开关 |
| `state.json` | 已上传仓库的内容指纹，可删除，删除后会重新上传一次 |

令牌以明文保存在当前 Windows 用户目录。电脑丢失或令牌泄露时，在网站撤销该设备即可。环境变量 `HUBSYNC_HOME` 可改用其他目录。

## 从源码运行

需要 Python 3.11 以上版本。以下命令从仓库根目录执行。

```powershell
python -m venv .venv-sync
.venv-sync/Scripts/python.exe -m pip install -r apps/sync-client/requirements.txt
$env:PYTHONPATH = "apps/sync-client"
.venv-sync/Scripts/python.exe -m hubsync            # 图形界面
.venv-sync/Scripts/python.exe -m hubsync --once     # 无界面同步一次，退出码 0 成功、1 有仓库失败、2 出错、3 需重新授权
.venv-sync/Scripts/python.exe -m hubsync --print    # 只输出库存文本，不联网
```

`--save-dir` 可临时指定存档目录或单个 `.sav` 文件。`--once` 使用配置文件中的站点和令牌，可配合任务计划程序定时运行。

## 打包 exe

在 Windows 上从仓库根目录执行：

```powershell
.venv-sync/Scripts/python.exe -m pip install -r apps/sync-client/requirements-build.txt
.venv-sync/Scripts/python.exe -m PyInstaller --noconfirm --distpath dist --workpath build apps/sync-client/hubsync.spec
```

生成 `dist/FoxholeHubSync.exe`。物品映射、城镇坐标和游戏模板在打包时从 `packages/game-data/sync` 带入，更新游戏数据后重新打包即可。exe 为窗口程序，无界面定时同步请使用源码方式的 `--once`。目前未接入自动构建，发布时手动上传到 Releases。

## 测试

```powershell
.venv/Scripts/python.exe -m pytest -q apps/sync-client/tests
```

测试使用虚构仓库数据，不需要真实存档或账号，并用服务端的 `hub.imports` 校验生成的文本能被站点解析。`tests/test_api.py` 中另有用设备令牌走真实接口的端到端测试。

## 与旧版工具的差异

- 不再直连云端数据库，也不需要 `sync_config.json`；只通过站点接口写入，权限由服务端校验。
- 不再自动重建网页上删除的仓库：已归档或删除的同名仓库会报告失败，需管理员在网页恢复。
- 物品映射与模板来自公开的游戏数据包，不再随工具单独维护。
- 署名使用设备所属账号，网页操作记录显示该账号。
