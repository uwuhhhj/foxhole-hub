"""Build supplemental production routes from a pinned Foxhole Wiki Cargo export."""

import hashlib
import json
import sys
from pathlib import Path

if __package__:
    from .import_game_data import OUT, norm_item_name, write_json
else:
    from import_game_data import OUT, norm_item_name, write_json

SHA = "126d9e462ed5771de6d2c36250dcbce2989c64442218e40e35f4c7b5f154e998"
URL = "https://raw.githubusercontent.com/quantumperception/foxhole-logistics/3e82c119e106ae4d0753e55877592d4cc654a5df/src/shared/data/recipes.json"
WIKI = "https://foxhole.wiki.gg/wiki/"
STATIONS = {
    "Factory": "工厂",
    "Garage": "车库",
    "Shipyard": "造船厂",
    "Construction Yard": "建造场",
    "Small Assembly Station": "小型装配站",
    "Large Assembly Station": "大型装配站",
    "Infantry Kit Factory": "步兵装备工厂",
    "Aircraft Maintenance Factory": "飞机维修厂",
    "Ammunition Factory": "弹药工厂",
    "Refinery": "精炼厂",
    "Oil Refinery": "炼油厂",
    "Aircraft Hangar": "飞机库",
    "Concrete Mixer": "混凝土搅拌机",
    "Materials Factory": "材料工厂",
    "Field Hospital": "战地医院",
    "Hospital": "医院",
    "Home Base": "大本营",
    "Medical Room": "医疗室",
    "Metalworks Factory": "金属加工厂",
    "Water Pump": "水泵",
    "Oil Well": "油井",
    "Offshore Platform": "海上平台",
    "BMS Bloodtender": "BMS Bloodtender",
    "Dry Dock": "干船坞",
}
# Vehicles the item table does not list yet (battle tanks, trains, large ships). They only feed the
# facility calculator, so they are kept apart from the item table under "products".
PRODUCT_SITES = {"Small Assembly Station", "Large Assembly Station", "Dry Dock"}
VEHICLE_TYPES = {
    "Battle Tank": ("战斗坦克", "Vehicles"),
    "Super Tank": ("超重型坦克", "Vehicles"),
    "Locomotive": ("机车", "Vehicles"),
    "Container Car": ("集装箱车厢", "Vehicles"),
    "Infantry Car": ("步兵车厢", "Vehicles"),
    "Flatbed Car": ("平板车厢", "Vehicles"),
    "Caboose": ("守车", "Vehicles"),
    "Combat Car": ("战斗车厢", "Vehicles"),
    "First Aid Car": ("急救车厢", "Vehicles"),
    "Long-Range Artillery Car": ("远程火炮车厢", "Vehicles"),
    "Small Train Locomotive": ("小型机车", "Vehicles"),
    "Small Liquid Container Car": ("小型液罐车厢", "Vehicles"),
    "Small Container Car": ("小型集装箱车厢", "Vehicles"),
    "Small Flatbed Car": ("小型平板车厢", "Vehicles"),
    "Small Box Car": ("小型厢式车厢", "Vehicles"),
    "Destroyer": ("驱逐舰", "Vehicles"),
    "Submarine": ("潜艇", "Vehicles"),
    "Aircraft Carrier": ("航空母舰", "Vehicles"),
    "Battleship": ("战列舰", "Vehicles"),
    "Base Ship": ("基地船", "Vehicles"),
    "Resource Ship": ("资源运输船", "Vehicles"),
    "Liquid Transport Ship": ("液体运输船", "Vehicles"),
    "Storage Ship": ("仓储船", "Vehicles"),
}
RAW = {
    "Salvage": "废料",
    "Components": "零件",
    "Sulfur": "硫磺",
    "Coal": "煤炭",
    "Coke": "焦炭",
    "Critically Wounded Soldier": "重伤士兵",
    "Aluminum": "铝",
    "Copper": "铜",
    "Iron": "铁",
}


def build(source):
    payload = source.read_bytes()
    if hashlib.sha256(payload).hexdigest() != SHA:
        raise ValueError("Unexpected recipe snapshot. Review the source before updating.")
    snapshot = json.loads(payload)
    aliases = json.loads((OUT / "aliases.json").read_text("utf8"))["aliases"]
    routes = {}
    products = {}
    vehicles = {v["name"]: v for v in snapshot["vehicles"]}

    def resolve(name):
        return aliases.get(norm_item_name(name.replace("⧸", "/")))

    def material(name, qty):
        return {"item": name, "item_id": resolve(name), "qty": qty}

    for r in snapshot["recipes"]:
        key = resolve(r["output"])
        v = vehicles.get(r["output"])
        if (
            not key
            and v
            and r["source"] in PRODUCT_SITES
            and r["faction"] != "WARDENS"
            and v["type"] in VEHICLE_TYPES
        ):
            key = v["codename"]
            zh, category = VEHICLE_TYPES[v["type"]]
            products[key] = {"en": r["output"], "zh": zh, "category": category, "faction": r["faction"]}
            # Icons downloaded from the Foxhole Wiki file pages (CC BY-NC-SA 4.0), one per codename.
            icon = f"calcicons/vehicles/{key}.png"
            if (OUT / icon).is_file():
                products[key]["icon"] = icon
        if not key:
            continue
        if not r["inputs"] and r["source"] not in {"Water Pump", "Oil Well", "Offshore Platform"}:
            continue
        if not r["inputs"] and r["source"] == "Offshore Platform":
            continue
        parts = [material(v["item"], v["qty"]) for v in r["inputs"]]
        if r["inputVehicle"]:
            parts.insert(0, {**material(r["inputVehicle"], 1), "base": True})
        route = {
            "site": r["source"],
            "upgrade": r["category"],
            "inputs": parts,
            "qty": r["outputQty"],
            "crate": r["crate"],
            "capacity": r["crateCapacity"],
            "seconds": r["timeSec"],
            "power": r["power"],
            "secondary": r["secondary"],
            "faction": r["faction"],
        }
        routes.setdefault(key, []).append(route)

    def add(name, site, upgrade, inputs, qty, capacity, power, seconds, page, preview=False):
        key = resolve(name)
        if not key:
            raise ValueError(name)
        rows = []
        for item, amount, *crate_size in inputs:
            row = material(item, amount)
            if crate_size:
                row["capacity"] = crate_size[0]
            rows.append(row)
        routes.setdefault(key, []).append(
            {
                "site": site,
                "upgrade": upgrade,
                "inputs": rows,
                "qty": qty,
                "crate": bool(capacity),
                "capacity": capacity,
                "power": power,
                "seconds": seconds,
                "url": WIKI + page,
                "preview": preview,
            }
        )

    kit = "Infantry Kit Factory"
    spec = "Special-Issue Firearms Assembly"
    small = "Small Arms Workshop"
    cm, pcm, em, he = (
        "Construction Materials",
        "Processed Construction Materials",
        "Explosive Powder",
        "Heavy Explosive Powder",
    )
    add("Manticore Mortar", kit, small, [(cm, 100), (pcm, 40)], 1, 3, 12, 100, "Manticore_Mortar")
    add(
        "White Ember Bomblet",
        kit,
        small,
        [(em, 200), (cm, 50)],
        5,
        15,
        12,
        16200,
        "Infantry_Kit_Factory",
    )
    add("White Arrow", kit, spec, [(cm, 65), (em, 500)], 10, 15, 12, 16200, "Infantry_Kit_Factory")
    add(
        "The P-A-C “Bastard” Burst Launcher",
        kit,
        spec,
        [("Carnyx Anti-Tank Rocket Launcher", 1, 5), (pcm, 3)],
        1,
        5,
        12,
        3600,
        "Infantry_Kit_Factory",
        True,
    )
    add(
        "Bolt of Zeus",
        kit,
        spec,
        [("Ignifist 30", 1, 10), (pcm, 10), ("Assembly Materials III", 5)],
        1,
        5,
        12,
        3600,
        "Bolt_of_Zeus",
        True,
    )
    add(
        "Cloud Tooth Rocket",
        "Ammunition Factory",
        None,
        [(cm, 4), (he, 10)],
        4,
        None,
        4,
        25,
        "Cloud_Tooth_Rocket",
        True,
    )
    add(
        "921 Ogre Rocket",
        "Ammunition Factory",
        "Rocket Battery Workshop",
        [(cm, 1), (he, 1)],
        1,
        None,
        None,
        None,
        "921_Ogre_Rocket",
        True,
    )
    # Legacy Chinese ID is still used by existing demand templates.
    routes["白余烬子母弹"] = routes["White Ember Bomblet"]
    for group in routes.values():
        for route in group:
            if route["site"] not in STATIONS:
                raise ValueError(route["site"])
            for v in route["inputs"]:
                if not v["item_id"] and v["item"] not in RAW:
                    raise ValueError(v["item"])
    acquisition = {}
    for keys, note, page in [
        (
            ["PistolC", "PistolW", "WorkHammer", "SoldierUniformC", "SoldierUniformW"],
            "部署或重生时随身配发，手枪和制服按阵营区分。",
            "Soldier",
        ),
        (["RareMetal"], "在废料场采集时有机会获得。", "Rare_Metal"),
        (["RelicMaterials"], "遗迹战争期间从残骸中回收。", "Wreckage"),
        (
            [
                "AircraftPartSmall" + part + "Wrecked" + side
                for part in ("Engine", "Mechanical")
                for side in "CW"
            ],
            "由飞机受损产生，可在飞机维修厂修复。",
            "Aircraft_Parts",
        ),
    ]:
        for key in keys:
            acquisition[key] = {"note": note, "url": WIKI + page}
    acquisition["建筑部件"] = {
        "note": "旧名称无法区分两种部件，请核对 Construction Parts 和 Structure Parts。"
    }
    return {
        "acquisition": acquisition,
        "source": URL,
        "fetched_at": snapshot["fetchedAt"],
        "license": "CC BY-NC-SA 4.0",
        "attribution": "Foxhole Wiki contributors, via quantumperception/foxhole-logistics. Filtered, translated and linked to SDE ids. Additional wiki routes cite their source.",
        "stations": STATIONS,
        "raw": RAW,
        "routes": routes,
        "products": products,
    }


if __name__ == "__main__":
    write_json("production.json", build(Path(sys.argv[1])), 2)
