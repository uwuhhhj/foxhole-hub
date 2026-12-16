"""同步引擎：存档仓库 → 游戏原样文本 → parse/batch → 逐仓新建、快照或重新同步。

规则：
- 只用站点 HTTPS 接口，一次请求只写一个仓库，使用解析返回的版本号。
- observed_at 取存档记录的采集时间（UTC），没有采集时间的仓库跳过。
- 公共仓库默认跳过；勾选后仅管理员账号上传。
- 全零仓库跳过并报告，不自动发送 confirm_empty。
- 409 重新解析一次再试，仍失败则跳过；401 停止并要求重新授权。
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
    "admin_required": "需要管理员权限",
    "warehouse_inactive": "仓库已归档或删除",
    "access_mismatch": "权限与站点记录不一致",
    "ambiguous_rows": "同名物品行数与站点不一致，请在网页核对",
    "stale_snapshot": "站点已有同一时间或更新的数据",
    "warehouse_identity_reserved": "同名仓库已归档或删除",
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


class Syncer:
    def __init__(self, client, state: dict, include_public=False):
        self.client = client
        self.state = state
        self.include_public = include_public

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
            if text.is_public(sp) and me["role"] != "admin":
                report.add(label, "skipped", "公共仓库仅管理员可同步")
                continue
            when = text.observed_at(sp)
            if when is None:
                report.add(label, "skipped", "存档没有采集时间")
                continue
            if text.total(sp) == 0:
                report.add(label, "skipped", "整仓为零或游戏尚未写入数据，未上传")
                continue
            key, sig = text.pile_key(sp), text.signature(sp)
            if not force and self.state.get(key) == sig:
                report.add(label, "unchanged")
                continue
            jobs.append({"sp": sp, "label": label, "key": key, "sig": sig, "when": when})
        for i in range(0, len(jobs), BATCH):
            chunk = jobs[i : i + BATCH]
            items = self._parse(chunk)
            for job, item in zip(chunk, items, strict=True):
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
        if item.get("error"):
            report.add(label, "failed", describe(item["error"]))
            return
        sections = item["preview"]["sections"]
        if _zero(sections):
            report.add(label, "skipped", "整仓为零，未上传；如需清零请在网页确认")
            return
        snap = {
            "observed_at": job["when"].isoformat().replace("+00:00", "Z"),
            "sections": sections,
            "complete": True,
        }
        # 旧版服务器不返回坐标，也不接受该字段。
        if position := (item.get("header") or {}).get("position"):
            snap["position"] = position
        try:
            if not item.get("warehouse_id"):
                header = item["header"]
                body = {k: header[k] for k in ("region", "town", "structure", "name")}
                body |= snap | {"access": item.get("access") or header.get("access") or "Private"}
                self.client.request("POST", "/inventory/warehouses", body)
                status = "created"
            else:
                wid = item["warehouse_id"]
                payload = snap | {"version": item["version"]}
                if item.get("status") == "paused":
                    self.client.request("POST", f"/inventory/warehouses/{wid}/resync", payload)
                    status = "resynced"
                else:
                    self.client.request("PUT", f"/inventory/warehouses/{wid}/snapshot", payload)
                    status = "updated"
        except AuthError:
            raise
        except ApiError as e:
            if e.status == 409 and e.detail == "stale_snapshot":
                # 站点已有同一时间或更新的数据，记下指纹避免反复上传。
                self.state[job["key"]] = job["sig"]
                report.add(label, "unchanged", describe(e.detail))
                return
            if e.status == 409 and not retried:
                fresh = self._parse([job])[0]
                self._one(job, fresh, report, retried=True)
                return
            report.add(label, "failed", describe(e.detail))
            return
        self.state[job["key"]] = job["sig"]
        report.add(label, status, f"{sum(len(s['rows']) for s in sections)} 行")
