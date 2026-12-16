# game-data

Foxhole 静态游戏数据包（类似 EVE 的 SDE）：物品、分类、地区、生产配方、同步工具映射和图标。数据来自旧版后勤工具站，由 `scripts/import_game_data.py` 生成。除 `normalize.js`、`normalize.py` 和本文件外，其余文件都不要手改。

Foxhole 由 Siege Camp 开发。游戏名称、物品名和图标归各自权利方所有。

## 文件

| 文件 | 内容 |
| --- | --- |
| `items.json` | 规范物品表，以物品 id 为键。字段：`code`、`code_source`、`names{display,en?,zh?}`、`aliases[]`、`category`、`cratable`、`large`、`icon`、`verified`、`faction`、`combat_vehicle` |
| `aliases.json` | `aliases`：归一化名称到物品 id；`display`：归一化名称到工具显示名；`display_exact`：未归一化的旧键到显示名；`icons`：归一化名称到图标 |
| `categories.json` | `order`：10 个分类的顺序；`categories`：中文名 `zh`、颜色 `color`、图标符号 `symbol`；`legacy`：旧分类到新分类的映射；`calc_categories`：生产计算器分类 |
| `classification.json` | 战斗载具 code 和名称、阵营例外表和阵营规则 |
| `regions.json` | `names`：地图内部 Hex id 到显示名；`loose`：松散键到显示名 |
| `recipes.json` | 生产计算器的 214 条配方（成本、单批产量、制作地点等），每条附 `item_id` 和 `icon`（可能为 null） |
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

## 重新生成

```
python scripts/import_game_data.py <旧站目录>
```

源数据数量变化时脚本会报错退出。确认变化属实后，加 `--allow-count-change` 重跑。内容不变时重跑结果逐字节相同，`manifest.json` 沿用原日期。
