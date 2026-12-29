"""同步引擎：存档仓库 → 游戏原样文本 → parse/batch → 逐仓新建、快照或重新同步。

规则：
- 只用站点 HTTPS 接口，一次请求只写一个仓库，使用解析返回的版本号。
- observed_at 取存档记录的采集时间（UTC），没有采集时间的仓库跳过。
- 公共仓库默认跳过；勾选后仅管理员账号上传。
- 有采集时间的空库存可更新已有仓库，不新建空仓。
- 仅版本冲突时重新解析一次，目标变化或重试失败则停止该仓写入；401 停止并要求重新授权。
"""

from dataclasses import dataclass, field

from . import text
from .api import ApiError, AuthError

BATCH = 40


@dataclass
class Result:
    label: str
    status: str  # created / updated / resynced / unchanged / skipped / failed
    message: str = ""


@dataclass
class Report:
    results: list[Result] = field(default_factory=list)
    role: str | None = None

    def add(self, label, status, message=""):
        self.results.append(Result(label, status, message))

    def count(self, *statuses):
        return sum(r.status in statuses for r in self.results)

    def summary(self):
        uploaded = self.count("created", "updated", "resynced")
        unchanged, skipped, failed = (self.count(s) for s in ("unchanged", "skipped", "failed"))
        return f"上传 {uploaded} · 未变 {unchanged} · 跳过 {skipped} · 失败 {failed}"


ERRORS = {
    "ambiguous_location": "同一地点存在多条记录，已停止写入，请管理员核对",
    "admin_required": "需要管理员权限",
    "warehouse_inactive": "仓库已归档或删除",
    "access_mismatch": "权限与站点记录不一致",
    "ambiguous_fort_parts": "请先在网页核对并清零旧建筑部件，再导入两种独立物品",
    "outdated_sync_template": "请更新同步工具后重新读取存档",
    "ambiguous_rows": "同名物品行数与站点不一致，请在网页核对",
    "snapshot_time_conflict": "采集时间相同但库存内容不同，请核对原始记录",
    "stale_snapshot": "站点已有更新的数据",
    "warehouse_identity_reserved": "同名仓库已存在或已归档",
    "future_observation": "存档时间晚于服务器时间，请检查本机时钟",
    "confirm_zero_inventory": "整仓为零，需在网页确认清零",
    "version_conflict": "站点数据刚被修改",
}


def describe(detail) -> str:
    if isinstance(detail, str):
        return ERRORS.get(detail, detail)
    return str(detail)


def _zero(sections):
    return not any(r["qty"] for s in sections for r in s["rows"])


def reconcile_extras(sp, previous, item, sections):
    """Clear omitted extra rows only on top of this client's last successful write."""
    groups, _ = text.body(sp)
    index = len({entry["seg"] for entry in text.template()})
    extra = groups[index] if len(groups) > index else []
    current = {name: qty for name, qty in extra}
    if len(current) != len(extra):
        raise ValueError("模板外装备存在同名行，请核对存档")
    if (
        isinstance(previous, dict)
        and item.get("warehouse_id")
        and previous.get("id") == item["warehouse_id"]
        and previous.get("version") == item["version"]
        and index < len(sections)
    ):
        old = previous.get("extra", {})
        if isinstance(old, dict):
            for row in sections[index]["rows"]:
                name = row["name"]
                if name not in current and old.get(name) == row["qty"]:
                    row["qty"] = 0
    return current


class Syncer:
    def __init__(self, client, state: dict, include_public=False, *, confirm_create=None):
        self.client = client
        self.state = state
        self.include_public = include_public
        self.confirm_create = confirm_create

    def run(self, piles: list[dict], force=False) -> Report:
        report = Report()
        me = self.client.me()
        report.role = me["role"]
        jobs = []
        for sp in piles:
            label = text.label(sp)
            if text.is_public(sp) and not self.include_public:
                report.add(label, "skipped", "公共仓库默认不同步")
                continue
            if text.is_public(sp) and me["role"] not in ("admin", "super_admin"):
                report.add(label, "skipped", "公共仓库仅管理员可同步")
                continue
            if text.identity(sp)["town_unknown"] or not (sp.get("type") or "").strip():
                report.add(label, "skipped", "无法确定据点或建筑，请核对存档")
                continue
            when = text.observed_at(sp)
            if when is None:
                report.add(label, "skipped", "存档没有采集时间")
                continue
            items = sp.get("items")
            if not isinstance(items, list) or any(
                not isinstance(row, dict)
                or type(row.get("quantity")) is not int
                or row["quantity"] < 0
                for row in items
            ):
                report.add(label, "skipped", "存档物品列表缺失或数量异常，未上传")
                continue
            key, sig = text.pile_key(sp), text.signature(sp)
            jobs.append(
                {
                    "sp": sp,
                    "label": label,
                    "key": key,
                    "sig": sig,
                    "when": when,
                    "empty": text.total(sp) == 0,
                }
            )
        for i in range(0, len(jobs), BATCH):
            chunk = jobs[i : i + BATCH]
            items = self._parse(chunk)
            for job, item in zip(chunk, items, strict=True):
                last = self.state.get(job["key"])
                # Even an unchanged save must be matched against the current server.
                if (
                    not force
                    and not item.get("error")
                    and item.get("warehouse_id")
                    and isinstance(last, dict)
                    and last.get("sig") == job["sig"]
                    and last.get("id") == item["warehouse_id"]
                    and last.get("version") == item["version"]
                ):
                    report.add(
                        job["label"], "unchanged", f"已核对站点 v{item['version']}，存档未变"
                    )
                    continue
                if (
                    item.get("warehouse_id")
                    and isinstance(last, dict)
                    and last.get("id")
                    and last["id"] != item["warehouse_id"]
                    and last.get("sig") == job["sig"]
                    and not force
                ):
                    report.add(
                        job["label"], "failed", "同名仓库编号已变化，请核对后再手动同步选中仓库"
                    )
                    continue
                self._one(job, item, report)
        return report

    def _parse(self, jobs):
        body = "\n\n".join(text.game_text(j["sp"]) for j in jobs)
        items = self.client.request("POST", "/inventory/parse/batch", {"text": body})
        if len(items) != len(jobs):
            raise ApiError(0, "parse_mismatch")
        return items

    def _one(self, job, item, report, retried=False):
        label = job["label"]
        if (
            job["empty"]
            and not item.get("warehouse_id")
            and item.get("error") in (None, "admin_required")
        ):
            report.add(label, "skipped", "未匹配已有仓库，不新建空仓")
            return
        if (
            report.role not in ("admin", "super_admin")
            and not item.get("warehouse_id")
            and item.get("error") in (None, "admin_required")
        ):
            report.add(label, "skipped", "未匹配已有仓库，请管理员核对地点、仓名并建仓")
            return
        if item.get("error"):
            report.add(label, "failed", describe(item["error"]))
            return
        sections = item["preview"]["sections"]
        try:
            extra = reconcile_extras(job["sp"], self.state.get(job["key"]), item, sections)
        except ValueError as exc:
            report.add(label, "failed", str(exc))
            return
        if _zero(sections) != job["empty"]:
            report.add(label, "skipped", "存档与站点预览的空仓状态不一致，请核对物品")
            return
        snap = {
            "observed_at": job["when"].isoformat().replace("+00:00", "Z"),
            "sections": sections,
            "complete": True,
        }
        if job["empty"]:
            snap["confirm_empty"] = True
        # 旧版服务器不返回坐标，也不接受该字段。
        if position := (item.get("header") or {}).get("position"):
            snap["position"] = position
        try:
            if not item.get("warehouse_id"):
                header = item["header"]
                if not self.confirm_create or not self.confirm_create(header):
                    report.add(label, "skipped", "站点未找到此仓库，未确认新建")
                    return
                body = {k: header[k] for k in ("region", "town", "structure", "name")}
                body |= snap | {"access": item.get("access") or header.get("access") or "Private"}
                saved = self.client.request("POST", "/inventory/warehouses", body)
                status = "created"
            else:
                wid = item["warehouse_id"]
                payload = snap | {"version": item["version"]}
                if item.get("status") == "paused":
                    saved = self.client.request(
                        "POST", f"/inventory/warehouses/{wid}/resync", payload
                    )
                    status = "resynced"
                else:
                    saved = self.client.request(
                        "PUT", f"/inventory/warehouses/{wid}/snapshot", payload
                    )
                    status = "updated"
        except AuthError:
            raise
        except ApiError as e:
            if e.status == 409 and e.detail == "stale_snapshot":
                # 保留最后成功写入的指纹，不把旧快照记成成功。
                report.add(label, "unchanged", describe(e.detail))
                return
            if e.status == 409 and e.detail == "version_conflict" and not retried:
                fresh = self._parse([job])[0]
                if any(item.get(k) != fresh.get(k) for k in ("warehouse_id", "access", "status")):
                    report.add(label, "failed", "仓库匹配或状态已变化，请核对后重新同步")
                    return
                self._one(job, fresh, report, retried=True)
                return
            report.add(label, "failed", describe(e.detail))
            return
        self.state[job["key"]] = {
            "sig": job["sig"],
            "id": saved.get("id"),
            "version": saved.get("version"),
            "extra": extra,
        }
        report.add(label, status, f"{sum(len(s['rows']) for s in sections)} 行")
