"""Foxhole Hub 后勤播报：/后勤 查询缺货与待运前线，/后勤订阅 让本会话接收主动推送。"""

from __future__ import annotations

import asyncio
import base64
from datetime import datetime, timedelta, timezone

import aiohttp
from astrbot.api import AstrBotConfig, logger
from astrbot.api.event import AstrMessageEvent, MessageChain, filter
from astrbot.api.star import Context, Star

from .report import Pusher, render

try:
    from .card import find_fonts, render_png
except ImportError:  # 没有 Pillow 时只发文字。
    find_fonts = render_png = None

KINDS = {
    "缺货": "make",
    "制造": "make",
    "生产": "make",
    "待运": "ship",
    "运输": "ship",
    "前线": "ship",
}
REASONS = {"daily": "后勤播报", "urgent": "新增一级缺货", "change": "后勤需求有变化"}


class HubError(Exception):
    pass


class FoxholeHub(Star):
    def __init__(self, context: Context, config: AstrBotConfig):
        super().__init__(context)
        self.config = config
        self.pusher = Pusher()
        self.icons: dict[str, bytes] = {}
        self.task: asyncio.Task | None = None
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return
        self.start()

    async def initialize(self):
        self.start()

    def start(self):
        if self.task is None or self.task.done():
            self.task = asyncio.create_task(self.loop())

    async def terminate(self):
        if self.task:
            self.task.cancel()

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

    async def compose(
        self, data: dict, *, kind="", min_prio=0, title="后勤需求"
    ) -> list[MessageChain]:
        """先发图片（失败时发文字），再单独发一条网页提示，链接被平台拒绝也不影响前一条。"""
        fonts = None
        if render_png and self.config.get("send_image", True):
            fonts = await asyncio.to_thread(find_fonts, str(self.config.get("font_path") or ""))
        first = None
        if fonts:
            limit = max(1, int(self.config.get("image_max_items") or 20))
            rows = [*data["make"][:limit], *data["ship"][:limit]]
            base = str(self.config.get("hub_url") or "").strip().rstrip("/")
            try:
                await self.load_icons(base, {r.get("icon") for r in rows})
                at = datetime.fromisoformat(data["generated_at"]).astimezone(self.zone())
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

    def subscribers(self) -> list[str]:
        return list(self.config.get("subscribers") or [])

    def save_subscribers(self, umos: list[str]):
        self.config["subscribers"] = umos
        self.config.save_config()

    @filter.command("后勤")
    async def query(self, event: AstrMessageEvent, kind: str = ""):
        """查询后勤需求。可加「缺货」或「待运」只看一类。"""
        try:
            data = await self.fetch()
        except HubError as e:
            yield event.plain_result(str(e))
            return
        for chain in await self.compose(data, kind=KINDS.get(kind.strip(), "")):
            yield event.chain_result(chain.chain)

    @filter.command("后勤订阅")
    async def subscribe(self, event: AstrMessageEvent):
        """在当前会话接收后勤推送。"""
        umo = event.unified_msg_origin
        umos = self.subscribers()
        if umo in umos:
            yield event.plain_result("本会话已经订阅后勤推送。")
            return
        self.save_subscribers([*umos, umo])
        self.start()
        yield event.plain_result(
            "已订阅后勤推送。需求变化或到达定时播报时间时会发到这里，发送 /后勤退订 取消。"
        )

    @filter.command("后勤退订")
    async def unsubscribe(self, event: AstrMessageEvent):
        umo = event.unified_msg_origin
        umos = self.subscribers()
        if umo not in umos:
            yield event.plain_result("本会话没有订阅后勤推送。")
            return
        self.save_subscribers([u for u in umos if u != umo])
        yield event.plain_result("已取消后勤推送。")

    async def loop(self):
        while True:
            try:
                await self.tick()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - 单次失败不能结束轮询。
                logger.exception("Foxhole Hub 后勤轮询失败")
            await asyncio.sleep(60 * max(1, int(self.config.get("poll_minutes") or 10)))

    async def tick(self):
        umos = self.subscribers()
        if not umos:
            return
        try:
            data = await self.fetch()
        except HubError as e:
            logger.warning(f"Foxhole Hub 后勤轮询：{e}")
            return
        min_prio = int(self.config.get("min_prio") or 0)
        reason = self.pusher.check(
            data,
            datetime.now(timezone.utc).astimezone(self.zone()),
            min_prio=min_prio,
            on_change=bool(self.config.get("push_on_change", True)),
            cooldown=int(self.config.get("cooldown_minutes") or 0),
            times=list(self.config.get("daily_times") or []),
        )
        if not reason:
            return
        chains = await self.compose(data, min_prio=min_prio, title=REASONS[reason])
        for umo in umos:
            for chain in chains:
                try:
                    await self.context.send_message(umo, chain)
                except Exception:  # noqa: BLE001 - 一条失败不影响其他消息和会话。
                    # QQ 官方机器人未开启「主动在群聊内发言」、超过频控或链接未备案时会失败。
                    logger.exception(f"Foxhole Hub 推送失败：{umo}")
