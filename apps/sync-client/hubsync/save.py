"""查找并读取 Foxhole 本地存档。存档解析依赖 fs-sav（MIT，PyPI）。"""

import os
from pathlib import Path


class SaveError(RuntimeError):
    pass


def default_dir() -> Path | None:
    base = os.environ.get("LOCALAPPDATA")
    return Path(base) / "Foxhole" / "Saved" / "SaveGames" if base else None


def find_saves(directory: str | os.PathLike | None = None) -> list[Path]:
    """手动指定的目录优先，否则用游戏默认目录，再退回 fs-sav 的自动查找。"""
    if directory:
        folder = Path(directory)
        if folder.is_file():
            return [folder]
        return sorted(folder.glob("*_MapData.sav"))
    folder = default_dir()
    if folder and folder.is_dir():
        found = sorted(folder.glob("*_MapData.sav"))
        if found:
            return found
    try:
        import fs_sav
    except ImportError:
        return []
    return [Path(f["path"]) for f in fs_sav.find_save_files()]


def files_signature(files: list[Path]) -> tuple:
    """存档文件的修改时间与大小，用于低成本检测变化。"""
    out = []
    for f in files:
        try:
            st = f.stat()
        except OSError:
            continue
        out.append((str(f), st.st_mtime_ns, st.st_size))
    return tuple(out)


def read_stockpiles(files: list[Path]) -> tuple[list[dict], list[str]]:
    """返回 (仓库列表, 警告)。单个存档读取失败不影响其他存档。"""
    try:
        import fs_sav
    except ImportError:
        raise SaveError(
            "缺少 fs-sav：请执行 pip install -r apps/sync-client/requirements.txt"
        ) from None
    piles, warnings = [], []
    for f in files:
        try:
            piles.extend(fs_sav.parse_save(str(f)))
        except Exception as ex:  # noqa: BLE001 存档损坏或格式更新时跳过该文件
            warnings.append(f"跳过 {f.name}：{ex}")
    return piles, warnings
