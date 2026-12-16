"""从官方 War API 仓库下载地区底图和建筑图标，转成 webp，写入 packages/game-data/maps。

来源 https://github.com/clapfoot/warapi ，许可为 CC BY-NC 4.0，网页须注明来源且不得商用。
需要 Pillow。游戏更新地图后重新运行：python scripts/import_maps.py
"""

import io
import json
import shutil
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image

DATA = Path(__file__).resolve().parents[1] / "packages" / "game-data"
OUT = DATA / "maps"
RAW = "https://raw.githubusercontent.com/clapfoot/warapi/{commit}/Images/{path}"
COMMIT = "https://api.github.com/repos/clapfoot/warapi/commits/master"
LIST = "https://api.github.com/repos/clapfoot/warapi/contents/Images/Maps?ref={commit}"
ICONS = {
    "seaport": "Seaport",
    "depot": "StorageFacility",
    "factory": "Factory",
    "mpf": "MassProductionFactory",
    "refinery": "Manufacturing",
}


def fetch(url):
    with urllib.request.urlopen(url, timeout=60) as response:
        return response.read()


def read(path):
    return json.loads((DATA / path).read_text("utf8"))


def main():
    commit = json.loads(fetch(COMMIT))["sha"]
    files = {
        x["name"][3:-4].lower().removesuffix("hex"): x["name"]
        for x in json.loads(fetch(LIST.format(commit=commit)))
        if x["name"].startswith("Map")
    }
    names, towns = read("regions.json")["names"], read("sync/map_towns.json")
    shutil.rmtree(OUT, ignore_errors=True)
    OUT.mkdir()

    def convert(path, target, quality):
        image = Image.open(io.BytesIO(fetch(RAW.format(commit=commit, path=path))))
        image.convert("RGBA").save(OUT / target, quality=quality, method=6)
        return image.size

    def region(hex_id):
        key = hex_id.lower().removesuffix("hex")
        size = convert("Maps/" + files[key], key + ".webp", 78)
        labels = [[t["text"], t["type"] == "Major", t["x"], t["y"]] for t in towns[hex_id]["towns"]]
        return names[hex_id], {"hex": hex_id, "image": key + ".webp", "size": size, "towns": labels}

    known = [h for h in towns if h in names and h.lower().removesuffix("hex") in files]
    with ThreadPoolExecutor(6) as pool:
        regions = dict(pool.map(region, known))
    for name, icon in ICONS.items():
        convert(f"MapIcons/MapIcon{icon}.TGA", name + ".webp", 90)
    index = {"source": "https://github.com/clapfoot/warapi", "commit": commit, "regions": regions}
    (OUT / "index.json").write_text(
        json.dumps(index, ensure_ascii=False, indent=1, sort_keys=True) + "\n", "utf8", newline="\n"
    )
    print(len(regions), "regions; skipped", sorted(set(towns) - set(known)))


if __name__ == "__main__":
    main()
