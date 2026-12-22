"""Foxhole Hub 后勤播报：/后勤 查询缺货待造，/后勤 待运 查询待运前线，/后勤订阅 让本会话接收主动推送。

插件页面「运行看板」显示 Hub 连接、订阅会话、推送判断和时间轴，见 views/dashboard。
"""

from __future__ import annotations

import asyncio
import base64
import platform
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import aiohttp
from astrbot.api import AstrBotConfig, logger
from astrbot.api.event import AstrMessageEvent, MessageChain, filter
from astrbot.api.star import Context, Star

from .report import bad_times, clock, next_daily, parse_time, render
from .state import State, now_iso

try:
    from .card import check_font, find_fonts, render_png
except ImportError as e:  # 没有 Pillow 时只发文字。
    check_font = find_fonts = render_png = None
    CARD_ERROR = f"无法加载出图模块：{e}"
else:
    CARD_ERROR = ""

try:  # AstrBot 新版的插件 Web 接口。
    from astrbot.api.web import json_response
    from astrbot.api.web import request as web_request

    async def web_body() -> dict:
        return await web_request.json(default={}) or {}
except ImportError:  # 旧版直接用 Quart。
    try:
        from quart import jsonify as json_response
        from quart import request as web_request

        async def web_body() -> dict:
            return await web_request.get_json(silent=True) or {}
    except ImportError:
        json_response = web_request = web_body = None

NAME = "astrbot_plugin_foxhole_hub"


def data_dir() -> Path:
    try:
        from astrbot.api.util import get_astrbot_plugin_data_path
    except ImportError:
        try:
            from astrbot.core.utils.astrbot_path import get_astrbot_plugin_data_path
        except ImportError:
            return Path("data/plugin_data") / NAME
    return Path(get_astrbot_plugin_data_path()) / NAME


DATA = data_dir()
FONT_FILE = DATA / "font"
# 思源黑体（Noto Sans SC，SIL OFL），先走 jsDelivr，再走 GitHub。
FONT_URLS = [
    "https://cdn.jsdelivr.net/gh/notofonts/noto-cjk@main/Sans/SubsetOTF/SC/NotoSansSC-Regular.otf",
    "https://raw.githubusercontent.com/notofonts/noto-cjk/main/Sans/SubsetOTF/SC/NotoSansSC-Regular.otf",
]

KINDS = {
    "缺货": "make",
    "制造": "make",
    "生产": "make",
    "待运": "ship",
    "运输": "ship",
    "前线": "ship",
}
REASONS = {
    "daily": "后勤播报",
    "urgent": "新增一级缺货",
    "change": "后勤需求有变化",
    "manual": "后勤播报",
}
# 这些适配器的主动消息受平台限制，看板和诊断里提醒。
LIMITED = {"qq_official", "qq_official_webhook"}


class HubError(Exception):
    pass


def short(e: BaseException) -> str:
    return (str(e) or type(e).__name__)[:300]


class FoxholeHub(Star):
    def __init__(self, context: Context, config: AstrBotConfig):
        super().__init__(context)
        self.config = config
        self.state = State(DATA / "state.json")
        self.migrate()
        self.icons: dict[str, bytes] = {}
        self.font_lock = asyncio.Lock()
        self.tick_lock = asyncio.Lock()
        self.font_retry = 0.0
        self.font_error = ""
        self.task: asyncio.Task | None = None
        self.next_at: datetime | None = None
        self.hub: dict = {}  # 最近一次读取 Hub 的结果
        self.snapshot: dict | None = None  # 最近一次读到的摘要
        self.last_why = ""
        self.register_pages()
        self.state.log("start", "插件已加载")
        self.persist()
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return
        self.start()

    def migrate(self):
        """旧版把订阅写在配置里，第一次运行时搬到状态文件。"""
        if self.state.migrated:
            return
        n = self.state.merge_subscribers([str(u) for u in self.config.get("subscribers") or []])
        if n:
            self.state.log("sub", f"从旧版配置迁移了 {n} 个订阅会话")
        self.persist()

    def persist(self):
        try:
            self.state.save()
        except OSError:
            logger.exception("Foxhole Hub 保存状态失败")

    async def initialize(self):
        self.start()

    def start(self):
        if self.task is None or self.task.done():
            self.task = asyncio.create_task(self.loop())

    async def terminate(self):
        if self.task:
            self.task.cancel()
        self.persist()

    async def fetch(self) -> dict:
        base = str(self.config.get("hub_url") or "").strip().rstrip("/")
        token = str(self.config.get("token") or "").strip()
        if not base or not token:
            raise HubError("插件还没有配置 Hub 网址和机器人令牌。")
        timeout = aiohttp.ClientTimeout(total=20)
        try:
            async with (
                aiohttp.ClientSession(timeout=timeout) as session,
                session.get(
                    base + "/api/v1/bot/logistics", headers={"Authorization": "Bearer " + token}
                ) as r,
            ):
                if r.status == 401:
                    raise HubError("机器人令牌无效或已被撤销，请管理员重新签发。")
                if r.status != 200:
                    raise HubError(f"Hub 返回 {r.status}，请稍后再试。")
                return await r.json()
        except (aiohttp.ClientError, asyncio.TimeoutError) as e:
            raise HubError("连不上 Hub，请稍后再试。") from e

    def limit(self) -> int:
        return max(1, int(self.config.get("max_items") or 10))

    def zone(self):
        return timezone(timedelta(hours=int(self.config.get("utc_offset", 8) or 0)))

    async def load_icons(self, base: str, paths: set[str]):
        """图标按路径缓存在内存里。单个图标失败时不画图标。"""
        missing = [p for p in paths if p and p not in self.icons]
        if not missing:
            return
        timeout = aiohttp.ClientTimeout(total=15)
        async with aiohttp.ClientSession(timeout=timeout) as session:

            async def one(path):
                try:
                    async with session.get(base + path) as r:
                        if r.status == 200:
                            self.icons[path] = await r.read()
                except (aiohttp.ClientError, asyncio.TimeoutError):
                    pass

            await asyncio.gather(*(one(p) for p in missing))

    async def fonts(self) -> tuple[tuple | None, str]:
        """返回字体和找不到时的原因。配置了下载地址时，第一次找不到会下载到插件数据目录。"""
        if not render_png:
            return None, CARD_ERROR
        if not self.config.get("send_image", True):
            return None, "配置里关闭了「以图片发送」"
        custom = str(self.config.get("font_path") or "").strip()
        if custom and not Path(custom).is_file():
            return None, f"找不到配置的字体文件 {custom}"
        found = await asyncio.to_thread(find_fonts, custom, str(FONT_FILE))
        urls = str(self.config.get("font_url") or "").split() or FONT_URLS
        if found or not urls:
            return (
                found,
                "" if found else "找不到中文字体，请填写「中文字体文件」或「字体下载地址」",
            )
        async with self.font_lock:
            # 下载失败后 10 分钟内不再重试，避免每条消息都等下载超时。
            if time.monotonic() < self.font_retry:
                return None, self.font_error
            errors = []
            for url in urls:
                try:
                    timeout = aiohttp.ClientTimeout(total=180)
                    async with (
                        aiohttp.ClientSession(timeout=timeout) as session,
                        session.get(url) as r,
                    ):
                        if r.status != 200:
                            errors.append(f"{url} 返回 {r.status}")
                            continue
                        body = await r.read()
                    await asyncio.to_thread(check_font, body)
                    FONT_FILE.parent.mkdir(parents=True, exist_ok=True)
                    part = FONT_FILE.with_suffix(".part")
                    part.write_bytes(body)
                    part.replace(FONT_FILE)
                    logger.info(f"Foxhole Hub 已从 {url} 下载字体 {len(body)} 字节")
                    break
                except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as e:
                    errors.append(f"{url} 失败：{e or type(e).__name__}")
            else:
                self.font_retry = time.monotonic() + 600
                self.font_error = "下载字体失败：" + "；".join(errors)
                return None, self.font_error
            found = await asyncio.to_thread(find_fonts, custom, str(FONT_FILE))
        return found, "" if found else "找不到中文字体，请填写「中文字体文件」或「字体下载地址」"

    async def compose(
        self, data: dict, *, kind="make", min_prio=0, title="后勤需求"
    ) -> list[MessageChain]:
        """先发图片（失败时发文字），再单独发一条网页提示，链接被平台拒绝也不影响前一条。"""
        fonts, why = await self.fonts()
        if why and self.config.get("send_image", True):
            logger.warning(f"Foxhole Hub 改发文字：{why}")
        first = None
        if fonts:
            limit = max(1, int(self.config.get("image_max_items") or 20))
            rows = data["ship"][:limit] if kind == "ship" else data["make"][: limit * 2]
            base = str(self.config.get("hub_url") or "").strip().rstrip("/")
            try:
                await self.load_icons(base, {r.get("icon") for r in rows})
                # Python 3.10 的 fromisoformat 不认 Z 后缀。
                at = datetime.fromisoformat(data["generated_at"].replace("Z", "+00:00"))
                at = at.astimezone(self.zone())
                png = await asyncio.to_thread(
                    render_png, data, fonts, icons=self.icons, kind=kind, limit=limit,
                    min_prio=min_prio, title=title, stamp=at.strftime("%m-%d %H:%M 更新"),
                )  # fmt: skip
                first = MessageChain().base64_image(base64.b64encode(png).decode())
            except Exception:  # noqa: BLE001 - 出图失败时改发文字。
                logger.exception("Foxhole Hub 后勤图片生成失败")
        if first is None:
            text = render(data, kind=kind, limit=self.limit(), min_prio=min_prio, title=title)
            first = MessageChain().message(text)
        chains = [first]
        hint = str(self.config.get("link_text") or "").strip()
        link = str(self.config.get("site_link") or "").strip()
        if link and self.config.get("include_link", True):
            hint = f"{hint}\n{link}" if hint else link
        if hint:
            chains.append(MessageChain().message(hint))
        return chains

    # ---------- 订阅与指令 ----------

    def times(self) -> list[str]:
        return [str(t) for t in self.config.get("daily_times") or [] if str(t).strip()]

    def now(self) -> datetime:
        return datetime.now(timezone.utc).astimezone(self.zone())

    def adapter(self, umo: str) -> str:
        """会话所在平台的适配器类型，例如 aiocqhttp、qq_official。找不到时返回空串。"""
        pid = umo.split(":", 1)[0]
        manager = getattr(self.context, "platform_manager", None)
        for inst in getattr(manager, "platform_insts", None) or []:
            try:
                meta = inst.meta()
            except Exception:  # noqa: BLE001, S112 - 只用于显示。
                continue
            if getattr(meta, "id", None) == pid:
                return str(getattr(meta, "name", "") or "")
        return ""

    @filter.command("后勤")
    async def query(self, event: AstrMessageEvent, kind: str = ""):
        """查询缺货待造。加「待运」查看待运前线。"""
        try:
            data = await self.fetch()
        except HubError as e:
            yield event.plain_result(str(e))
            return
        for chain in await self.compose(data, kind=KINDS.get(kind.strip(), "make")):
            yield event.chain_result(chain.chain)

    @filter.command("后勤诊断")
    async def diagnose(self, event: AstrMessageEvent):
        """检查出图环境、Hub 连接和推送设置。"""
        fonts, why = await self.fonts()
        lines = [f"Python {platform.python_version()}"]
        try:
            import PIL

            lines.append(f"Pillow {PIL.__version__}")
        except ImportError:
            lines.append("Pillow 未安装")
        lines.append(f"字体：{fonts[0][0]}（粗体 {fonts[1][0]}）" if fonts else f"不能出图：{why}")
        try:
            data = await self.fetch()
            lines.append(f"Hub 正常：缺货 {len(data['make'])} 项，待运 {len(data['ship'])} 项")
        except HubError as e:
            lines.append(f"Hub：{e}")
        umo = event.unified_msg_origin
        subs = self.state.subscribers
        lines.append(
            f"已订阅会话 {len(subs)} 个，本会话{'已' if umo in subs else '未'}订阅"
            f"，已缓存图标 {len(self.icons)} 个"
        )
        if self.adapter(umo) in LIMITED:
            lines.append("本会话来自 QQ 官方机器人，平台对主动消息有严格限制，定时推送可能被拒")
        times, bad = self.times(), bad_times(self.times())
        nd = next_daily(self.now(), times)
        lines.append(
            "定时播报："
            + ("、".join(clock(parse_time(t)) for t in times if parse_time(t)) or "未设置")
            + (f"（下一次 {nd:%m-%d %H:%M}）" if nd else "")
        )
        if bad:
            lines.append(f"无法识别的播报时间：{'、'.join(bad)}")
        if self.last_why:
            lines.append(f"上次轮询：{self.last_why}")
        fail = next(
            (e for e in reversed(self.state.events) if e["kind"] == "send" and not e.get("ok")),
            None,
        )
        if fail:
            lines.append(f"最近一次发送失败：{fail['at'][:16]} {fail.get('error', '')}")
        yield event.plain_result("\n".join(lines))

    @filter.command("后勤订阅")
    async def subscribe(self, event: AstrMessageEvent):
        """在当前会话接收后勤推送。"""
        umo = event.unified_msg_origin
        if umo in self.state.subscribers:
            yield event.plain_result("本会话已经订阅后勤推送。")
            return
        self.state.subscribers.append(umo)
        self.state.log("sub", "订阅推送", umo=umo)
        self.persist()
        self.start()
        text = "已订阅后勤推送。需求变化或到达定时播报时间时会发到这里，发送 /后勤退订 取消。"
        if not self.times():
            text += "\n目前没有设置每日定时播报，管理员可在插件配置里添加。"
        if self.adapter(umo) in LIMITED:
            text += "\nQQ 官方机器人对主动消息有严格限制，推送可能发不出来，可用 /后勤诊断 查看。"
        yield event.plain_result(text)

    @filter.command("后勤退订")
    async def unsubscribe(self, event: AstrMessageEvent):
        umo = event.unified_msg_origin
        if umo not in self.state.subscribers:
            yield event.plain_result("本会话没有订阅后勤推送。")
            return
        self.drop(umo, "群里退订")
        yield event.plain_result("已取消后勤推送。")

    def drop(self, umo: str, how: str):
        self.state.subscribers = [u for u in self.state.subscribers if u != umo]
        self.state.log("sub", f"取消订阅（{how}）", umo=umo)
        self.persist()

    # ---------- 轮询与推送 ----------

    async def loop(self):
        while True:
            try:
                await self.tick()
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001 - 单次失败不能结束轮询。
                logger.exception("Foxhole Hub 后勤轮询失败")
                self.state.log("error", f"轮询出错：{short(e)}")
                self.persist()
            # 平时按轮询间隔，临近定时播报时提前醒来，间隔再长也不会错过播报。
            now = self.now()
            delay = 60.0 * max(1, int(self.config.get("poll_minutes") or 10))
            nd = next_daily(now, self.times())
            if nd:
                delay = min(delay, max(5.0, (nd - now).total_seconds() + 5))
            self.next_at = now + timedelta(seconds=delay)
            await asyncio.sleep(delay)

    async def read_hub(self) -> dict | None:
        """读取摘要并记下结果；失败返回 None。错误只在变化时写进时间轴，避免刷屏。"""
        try:
            data = await self.fetch()
        except HubError as e:
            if self.hub.get("error") != str(e):
                self.state.log("error", f"读取 Hub 失败：{e}")
            logger.warning(f"Foxhole Hub 后勤轮询：{e}")
            self.hub = {"at": now_iso(), "ok": False, "error": str(e)}
            return None
        if self.hub and not self.hub.get("ok"):
            self.state.log("tick", "Hub 已恢复连接")
        self.hub = {"at": now_iso(), "ok": True}
        self.snapshot = data
        return data

    async def tick(self, manual: bool = False):
        async with self.tick_lock:
            data = await self.read_hub()
            umos = list(self.state.subscribers)
            if data is None:
                why = "读取 Hub 失败，本次不推送"
                reason = None
            elif not umos:
                why, reason = "没有订阅的会话", None
            else:
                min_prio = int(self.config.get("min_prio") or 0)
                p = self.state.pusher
                reason = p.check(
                    data,
                    self.now(),
                    min_prio=min_prio,
                    on_change=bool(self.config.get("push_on_change", True)),
                    cooldown=int(self.config.get("cooldown_minutes") or 0),
                    times=self.times(),
                )
                why = p.why
            ok = data is not None
            self.state.ticks.append({"at": now_iso(), "ok": ok, "push": reason or ""})
            if manual or reason or why != self.last_why:
                self.state.log(
                    "manual" if manual else "tick",
                    ("手动检查：" if manual else "") + why,
                    ok=ok,
                )
            self.last_why = why
            if reason:
                await self.push(data, reason, umos)
            self.persist()

    async def push(self, data: dict, reason: str, umos: list[str]) -> list[dict]:
        min_prio = 0 if reason == "manual" else int(self.config.get("min_prio") or 0)
        chains = await self.compose(data, min_prio=min_prio, title=REASONS[reason])
        self.state.log(
            "push",
            f"推送「{REASONS[reason]}」到 {len(umos)} 个会话",
            reason=reason,
            make=len(data["make"]),
            ship=len(data["ship"]),
        )
        results = []
        for umo in umos:
            error = ""
            for chain in chains:
                try:
                    sent = await self.context.send_message(umo, chain)
                except Exception as e:  # noqa: BLE001 - 一条失败不影响其他消息和会话。
                    # QQ 官方机器人未开启「主动在群聊内发言」、超过频控或链接未备案时会失败。
                    logger.exception(f"Foxhole Hub 推送失败：{umo}")
                    error = error or short(e)
                    continue
                if sent is False:
                    # send_message 找不到会话所在平台时不报错，只返回 False。
                    error = error or "找不到会话所在的平台，适配器可能已停用或改过 ID"
                    logger.warning(f"Foxhole Hub 推送失败：{umo} {error}")
            self.state.log(
                "send", "发送成功" if not error else "发送失败", umo=umo, ok=not error, error=error
            )
            results.append({"umo": umo, "ok": not error, "error": error})
        return results

    # ---------- 插件页面 ----------

    def register_pages(self):
        register = getattr(self.context, "register_web_api", None)
        if not register or not json_response:
            return
        for path, handler, methods, desc in [
            ("status", self.page_status, ["GET"], "后勤播报运行状态"),
            ("check", self.page_check, ["POST"], "立即轮询一次"),
            ("push", self.page_push, ["POST"], "立即推送"),
            ("unsubscribe", self.page_unsubscribe, ["POST"], "移除订阅会话"),
        ]:
            try:
                register(f"/{NAME}/{path}", handler, methods, desc)
            except Exception:  # noqa: BLE001 - 旧版 AstrBot 没有页面也照常运行。
                logger.exception("Foxhole Hub 注册插件页面接口失败")
                return

    def status(self) -> dict:
        now = self.now()
        times = self.times()
        nd = next_daily(now, times)
        last_send: dict[str, dict] = {}
        for e in self.state.events:
            if e["kind"] == "send" and e.get("umo"):
                last_send[e["umo"]] = e
        subs = []
        for umo in self.state.subscribers:
            parts = umo.split(":", 2)
            subs.append(
                {
                    "umo": umo,
                    "platform": parts[0],
                    "type": parts[1] if len(parts) > 2 else "",
                    "session": parts[-1],
                    "adapter": self.adapter(umo),
                    "limited": self.adapter(umo) in LIMITED,
                    "last": last_send.get(umo),
                }
            )
        snap = None
        if self.snapshot:
            d = self.snapshot
            snap = {
                "generated_at": d.get("generated_at"),
                "war_day": d.get("war_day"),
                "templates": d.get("templates") or [],
                "make_count": len(d["make"]),
                "ship_count": len(d["ship"]),
                "make": d["make"][:12],
                "ship": d["ship"][:12],
            }
        p = self.state.pusher
        cooldown = int(self.config.get("cooldown_minutes") or 0)
        return {
            "now": now.isoformat(timespec="seconds"),
            "utc_offset": int(self.config.get("utc_offset", 8) or 0),
            "running": bool(self.task and not self.task.done()),
            "next_tick": self.next_at.isoformat(timespec="seconds") if self.next_at else None,
            "configured": bool(self.config.get("hub_url") and self.config.get("token")),
            "hub_url": str(self.config.get("hub_url") or ""),
            "hub": self.hub,
            "snapshot": snap,
            "settings": {
                "poll_minutes": max(1, int(self.config.get("poll_minutes") or 10)),
                "push_on_change": bool(self.config.get("push_on_change", True)),
                "cooldown_minutes": cooldown,
                "min_prio": int(self.config.get("min_prio") or 0),
                "send_image": bool(self.config.get("send_image", True)),
                "times": [clock(parse_time(t)) for t in times if parse_time(t)],
                "bad_times": bad_times(times),
                "next_daily": nd.isoformat(timespec="seconds") if nd else None,
            },
            "pusher": {
                "why": self.last_why,
                "last_push": p.last.isoformat(timespec="seconds") if p.last else None,
                "cooldown_until": (p.last + timedelta(minutes=cooldown)).isoformat(
                    timespec="seconds"
                )
                if p.last
                else None,
                "fired": p.fired,
            },
            "subscribers": subs,
            "ticks": list(self.state.ticks),
            "events": list(self.state.events)[-200:],
        }

    async def page_status(self):
        return json_response(self.status())

    async def page_check(self):
        await self.tick(manual=True)
        return json_response(self.status())

    async def page_push(self):
        body = await web_body()
        umo = str(body.get("umo") or "")
        umos = [umo] if umo else list(self.state.subscribers)
        if not umos or any(u not in self.state.subscribers for u in umos):
            return json_response({"ok": False, "message": "没有可推送的订阅会话"})
        async with self.tick_lock:
            data = await self.read_hub()
            if data is None:
                self.persist()
                return json_response({"ok": False, "message": self.hub.get("error", "")})
            self.state.log("manual", "在看板手动推送")
            results = await self.push(data, "manual", umos)
            self.persist()
        return json_response({"ok": True, "results": results, "status": self.status()})

    async def page_unsubscribe(self):
        umo = str((await web_body()).get("umo") or "")
        if umo in self.state.subscribers:
            self.drop(umo, "看板移除")
        return json_response(self.status())
