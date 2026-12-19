# game-data

Foxhole 静态游戏数据包（类似 EVE 的 SDE）：物品、分类、地区、生产配方、同步工具映射和图标。数据来自旧版后勤工具站，由 `scripts/import_game_data.py` 生成。中文标签由 `scripts/item_labels_zh.json` 补充。设施与其他生产路径单独生成。不要手改生成文件。

Foxhole 由 Siege Camp 开发。游戏名称、物品名和图标归各自权利方所有。

## 文件

| 文件 | 内容 |
| --- | --- |
| `items.json` | 规范物品表，以物品 id 为键。字段：`code`、`code_source`、`names{display,en?,zh?}`、`aliases[]`、`category`、`cratable`、`large`、`icon`、`verified`、`faction`、`combat_vehicle` |
| `aliases.json` | `aliases`：归一化名称到物品 id；`display`：归一化名称到工具显示名；`display_exact`：未归一化的旧键到显示名；`icons`：归一化名称到图标 |
| `categories.json` | `order`：10 个分类的顺序；`categories`：中文名 `zh`、颜色 `color`、图标符号 `symbol`；`legacy`：旧分类到新分类的映射；`calc_categories`：生产计算器分类 |
| `classification.json` | 战斗载具 code 和名称、阵营例外表和阵营规则 |
| `regions.json` | `names`：地图内部 Hex id 到显示名；`loose`：松散键到显示名 |
| `recipes.json` | 原有工厂与大工厂计算器的 214 条配方（成本、单批产量、制作地点等），每条附 `item_id` 和 `icon`（可能为 null） |
| `production.json` | 按物品 ID 索引的生产路径，包含设施、改装底车、投入、产量、装箱单位、耗电和时长 |
| `valid_names.json` | 英文客户端完整库存中的 460 个物品名，含 `(Crate)` |
| `sync/*.json` | 存档同步用的物品映射、城镇坐标、官方 catalog 和库存模板 |
| `maps/` | 地区底图、建筑图标和 `index.json`（城镇标签坐标），由 `scripts/import_maps.py` 从官方 [War API 仓库](https://github.com/clapfoot/warapi)（CC BY-NC 4.0）下载并转成 webp，不计入 `manifest.json` |
| `icons/`、`calcicons/` | 物品图标和计算器图标。JSON 中的路径都相对于本目录 |
| `manifest.json` | 版本号（日期加内容哈希）、各项数量、每个文件的 sha256 |

## 物品 id

- 有游戏 code 时用 code，例如 `ATRifleLightC`。
- 没有 code 时用规范中文显示名，例如 `建筑部件`。
- `code_source` 取值：`legacy` 表示旧站已有该 code；`game_template` 表示从游戏导出模板补上或更正。
- `faction` 取值：先查 `classification.json` 的例外表，否则 code 以 `W` 结尾为 `W`，以 `C` 结尾为 `C`，其余为 null。

## 名称归一化

`normalize.js` 和 `normalize.py` 的实现相同。

1. `normItemName(name)`：
   - 去掉一个结尾的箱装后缀，匹配 `/[（(](?:箱装|crate)[）)]\s*$/i`。
   - 去掉首尾空白，按 JS 的 trim 规则。
   - 转为小写。
   - 把 `“”` 换成 `"`，把 `‘’` 换成 `'`。
2. `itemId(name)`：用 `normItemName(name)` 的结果查 `aliases`。
3. `canonItemName(name)`：
   - 先去掉首尾空白。若有箱装后缀，先去掉并记录。
   - 对剩余部分 `base` 依次查 `display[fold(base)]` 和 `display_exact[base]`。`fold` 指转小写并统一引号。
   - 查到就用查到的名称，否则用 `base`。
   - 原名有箱装后缀时，结果统一以 `（箱装）` 结尾。
4. `itemIcon(name)`：只去掉 `（箱装）`/`(箱装)` 后缀，归一后查 `icons`；查不到时再用 trim 加小写后的原名查一次。
5. `canonRegion(name)`：用 `regionLoose` 生成松散键后查 `loose`，查不到则原样返回。`regionLoose` 依次做以下处理：
   - NFD 分解后去掉附加符号。
   - 转为小写。
   - 去掉空白、`'`、`’`、`-`、`–`、`—`。
   - 去掉开头的 `the`。

`python packages/game-data/normalize.py` 会运行自检。在 JS 中可调用 `selfCheck(aliases, regions)`。

## 与旧站的差异

游戏导出模板 `sync/game_template.json` 与 `valid_names.json` 按行一一对应，以它为准：

- `迫击炮炮弹` 改为 `MortarAmmo`。旧站误标为燃烧弹 `MortarAmmoFlame`，因此 `Incendiary Mortar Shell` 现在归一为 `迫击炮燃烧弹`。
- 13 个缺少 code 的物品补上了 code。

- 同名的建筑部件按存档代码 FortConstructionPart、FortStructurePart 分开，使用各自英文名称。旧“建筑部件”未指定归属。
- 箱装能力同时参考已验证的导出模板。新增代码依据 [Foxhole Wiki Codenames](https://foxhole.wiki.gg/wiki/Codenames) 对应到原物品。保留旧 ID，避免现有需求模板断开关联。

## 中文显示与生产路径

`names.display` 保留型号并补充中文类别，已有中文显示名沿用原值。补充用语为项目译名。若显示名变化，`names.stock` 保留原始库存名，供趋势、查询和已有优先级使用。新增映射使用 `code_source=wiki`，库存分组和箱装状态仍以游戏导出为准。

`production.json` 由 [Foxhole Wiki](https://foxhole.wiki.gg/wiki/Production) 贡献者的 Cargo 表生成，使用 [2026-11-30 社区快照](https://github.com/quantumperception/foxhole-logistics/blob/3e82c119e106ae4d0753e55877592d4cc654a5df/src/shared/data/recipes.json)，补充 [步兵装备工厂](https://foxhole.wiki.gg/wiki/Infantry_Kit_Factory)、[Manticore Mortar](https://foxhole.wiki.gg/wiki/Manticore_Mortar) 等条目，来源见各行 url。筛选、中文翻译、物品关联及补录后的衍生数据独立按 [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/) 共享。站点使用者请保留署名。快照未注明游戏版本。

`calcicons/vehicles/` 是物品表尚未收录的载具（战斗坦克、火车、大船）的图标，按代号命名，取自 Foxhole Wiki 对应的 File 页面（如 [File:BattleTank.png](https://foxhole.wiki.gg/wiki/File:BattleTank.png)），同样按 CC BY-NC-SA 4.0 使用并保留署名。只在 `production.json` 的 `products` 里引用。

`qty` 是单批产量，`crate=true` 时按箱，`capacity` 为每箱件数。输入项有 capacity 时数量同样以箱计。power 为 MW，seconds 为秒，null 表示未知。preview 表示测试服参考值。`acquisition` 记录非生产获取途径及旧名称的核对提示。设施配方只在详情展示，不参与工厂队列或大工厂折扣。不要将缺少投入的未核实条目视为零成本。

生产来源有更新时先审查差异，更新 `scripts/import_production.py` 中固定的来源和 SHA-256。从根目录执行 `python scripts/import_production.py <下载的快照路径>`，再运行下方生成命令刷新清单。源快照不提交到 Git。

## 重新生成

```
python scripts/import_game_data.py <旧站目录>
```

源数据数量变化时脚本会报错退出。确认变化属实后，加 `--allow-count-change` 重跑。内容不变时重跑结果逐字节相同，`manifest.json` 沿用原日期。
