"""用户配置与同步状态，保存在 %APPDATA%\\FoxholeHub。令牌只存在本机用户目录。"""

import json
import os
from pathlib import Path

DEFAULTS = {
    "server": "",
    "token": "",
    "save_dir": "",
    "interval": 15,
    "auto": False,
    "include_public": False,
}


def home() -> Path:
    if os.environ.get("HUBSYNC_HOME"):
        return Path(os.environ["HUBSYNC_HOME"])
    base = os.environ.get("APPDATA") or os.path.expanduser("~/.config")
    return Path(base) / "FoxholeHub"


def _read(path: Path) -> dict:
    try:
        value = json.loads(path.read_text("utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(path: Path, value: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=1), "utf-8")
    os.replace(tmp, path)


def load() -> dict:
    cfg = {**DEFAULTS, **_read(home() / "config.json")}
    cfg["interval"] = max(5, int(cfg.get("interval") or DEFAULTS["interval"]))
    return cfg


def save(cfg: dict):
    _write(home() / "config.json", {k: cfg.get(k, v) for k, v in DEFAULTS.items()})


def load_state(server: str) -> dict:
    """已上传仓库的指纹。按站点区分，换站点后重新上传。"""
    state = _read(home() / "state.json")
    return state.get("piles", {}) if state.get("server") == server else {}


def save_state(server: str, piles: dict):
    _write(home() / "state.json", {"server": server, "piles": piles})
