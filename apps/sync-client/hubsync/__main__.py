"""命令行入口。

python -m hubsync            打开图形界面
python -m hubsync --once     读取存档并同步一次（无界面），按配置文件的站点与令牌
python -m hubsync --print    输出全部仓库的游戏原样文本，不联网
"""

import argparse
import sys

from . import config, save, text
from .api import ApiError, AuthError, Client
from .sync import Syncer


def read(cfg):
    files = save.find_saves(cfg.get("save_dir") or None)
    if not files:
        raise save.SaveError("没找到 Foxhole 存档（*_MapData.sav），可用 --save-dir 指定目录")
    piles, warnings = save.read_stockpiles(files)
    for w in warnings:
        print(w, file=sys.stderr)
    return piles


def once(cfg, force=False) -> int:
    client = Client(cfg["server"], cfg["token"])
    server = client.base
    state = config.load_state(server)
    piles = read(cfg)
    try:
        report = Syncer(client, state, cfg.get("include_public", False)).run(piles, force)
    finally:
        config.save_state(server, state)
    for r in report.results:
        print(f"[{r.status}] {r.label} {r.message}")
    print(report.summary())
    return 1 if report.count("failed") else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="hubsync", description="Foxhole Hub 存档同步")
    ap.add_argument("--once", action="store_true", help="同步一次后退出")
    ap.add_argument("--force", action="store_true", help="忽略本地指纹，重新上传全部仓库")
    ap.add_argument("--print", action="store_true", help="输出游戏原样文本")
    ap.add_argument("--save-dir", help="存档目录或 .sav 文件，覆盖配置")
    a = ap.parse_args(argv)
    cfg = config.load()
    if a.save_dir:
        cfg["save_dir"] = a.save_dir
    if not (a.once or a.print):
        from .gui import run

        run()
        return 0
    try:
        if a.print:
            print("\n\n".join(text.game_text(sp) for sp in read(cfg)))
            return 0
        return once(cfg, a.force)
    except AuthError as e:
        print(f"设备令牌无效或已撤销（{e.detail}），请在网站重新授权设备。", file=sys.stderr)
        return 3
    except (ApiError, ValueError, OSError, save.SaveError) as e:
        print(f"同步失败：{e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
