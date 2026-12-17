# -*- mode: python ; coding: utf-8 -*-
# 从仓库根目录执行：pyinstaller --noconfirm --distpath dist --workpath build apps/sync-client/hubsync.spec
# 物品映射、城镇坐标与游戏模板取自 packages/game-data/sync，打包进 exe 的 game-data/sync。
from pathlib import Path

from PyInstaller.utils.hooks import collect_all

root = Path(SPECPATH).resolve().parents[1]
sync = root / "packages" / "game-data" / "sync"
datas = [
    (str(sync / name), "game-data/sync")
    for name in ("item_map.json", "map_towns.json", "game_template.json")
]
datas.append((str(sync.parent / "regions.json"), "game-data"))
binaries = []
hiddenimports = ["fs_sav", "truststore"]
for package in ("fs_sav",):
    d, b, h = collect_all(package)
    datas += d
    binaries += b
    hiddenimports += h

a = Analysis(
    [str(Path(SPECPATH) / "launch.py")],
    pathex=[SPECPATH],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=["pytest"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="FoxholeHubSync",
    debug=False,
    strip=False,
    upx=False,
    console=False,
)
