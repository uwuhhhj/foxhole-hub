"""tkinter 图形界面。网络与存档读取在后台线程，结果经队列回到界面线程。"""

import queue
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from tkinter.scrolledtext import ScrolledText

from . import __version__, config, save, text
from .api import ApiError, AuthError, Client
from .sync import Syncer

FONT = ("Microsoft YaHei UI", 10)
MONO = ("Consolas", 10)
COLORS = {"created": "#1f9d55", "updated": "#1f9d55", "resynced": "#1f9d55"}
COLORS |= {"failed": "#d93025", "skipped": "#d9730d", "unchanged": "#646a73", "info": "#1f2329"}


STATES = {
    "unchanged": "已核对",
    "skipped": "已跳过",
    "failed": "失败",
    "created": "已新建",
    "updated": "已更新",
    "resynced": "已重同步",
    "empty": "空仓",
    "pending": "待核对",
}


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.cfg = config.load()
        self.piles: list[dict] = []
        self.view: list[int] = []
        self.events: queue.Queue = queue.Queue()
        self.busy = False
        self.synced_sig = None  # 上次成功同步时的存档文件指纹
        self.next_check = 0.0

        root.title("Foxhole Hub 存档同步 " + __version__)
        w = min(self.px(1100), int(root.winfo_screenwidth() * 0.94))
        h = min(self.px(700), int(root.winfo_screenheight() * 0.87))
        root.geometry(f"{w}x{h}")
        root.minsize(min(w, self.px(830)), min(h, self.px(480)))
        root.option_add("*Font", FONT)
        self.server = tk.StringVar(value=self.cfg["server"])
        self.token = tk.StringVar(value=self.cfg["token"])
        self.save_dir = tk.StringVar(value=self.cfg["save_dir"])
        self.auto = tk.BooleanVar(value=self.cfg["auto"])
        self.include_public = tk.BooleanVar(value=self.cfg["include_public"])
        self.show_public = tk.BooleanVar(value=False)
        self.interval = tk.IntVar(value=self.cfg["interval"])
        self.status = tk.StringVar(value="")
        self.search = tk.StringVar()
        self.summary = tk.StringVar(value="等待同步")
        self.endpoint = tk.StringVar(value=self.cfg["server"] or "请配置站点")
        self.heading = tk.StringVar()
        self.details = tk.StringVar()
        self.message = tk.StringVar()
        self.notice = tk.StringVar(value="正在读取本地存档…")
        self.results = {}
        self._layout()
        self.root.after(100, self.reload)
        self.root.after(200, self._pump)
        self.root.after(1000, self._tick)

    # ---------- 布局 ----------
    def _layout(self):
        style = ttk.Style(self.root)
        style.theme_use("clam")
        bg, ink, muted, green = "#f1f4f3", "#192f30", "#506663", "#116453"
        self.root.configure(bg=bg)
        style.configure(".", font=FONT, background=bg, foreground=ink)
        style.configure(
            "TButton",
            background="white",
            padding=(10, 6),
            borderwidth=1,
            bordercolor="#ccd8d4",
            lightcolor="white",
            darkcolor="white",
        )
        style.map("TButton", background=[("active", "#dbece6")])
        style.configure(
            "Primary.TButton",
            foreground="white",
            background=green,
            bordercolor=green,
            lightcolor=green,
            darkcolor=green,
        )
        style.map("Primary.TButton", background=[("active", "#084a3c")])
        style.configure("TEntry", padding=6)
        style.configure(
            "Treeview",
            rowheight=self.px(31),
            fieldbackground="white",
            background="white",
            borderwidth=0,
            foreground=ink,
        )
        style.map(
            "Treeview", background=[("selected", "#cbe9df")], foreground=[("selected", "#103f34")]
        )
        style.configure("Treeview.Heading", background="#e2ebe7", padding=6, relief="flat")
        style.configure("TNotebook.Tab", padding=(12, 6))
        style.map("TNotebook.Tab", background=[("selected", "white")])
        style.configure("Muted.TLabel", foreground=muted)
        style.configure("Title.TLabel", font=("Microsoft YaHei UI", 14, "bold"))
        top = ttk.Frame(self.root, padding=(16, 12, 16, 6))
        top.pack(fill="x")
        ttk.Label(top, text="Foxhole Hub   /   库存同步", style="Title.TLabel").pack(side="left")
        ttk.Button(top, text="连接设置", command=self.settings).pack(side="right")
        ttk.Label(top, textvariable=self.endpoint, style="Muted.TLabel").pack(side="right", padx=12)
        bar = ttk.Frame(self.root, padding=(16, 6, 16, 10))
        bar.pack(fill="x")
        self.sync_btn = ttk.Button(
            bar, text="同步全部", style="Primary.TButton", command=lambda: self.sync(False)
        )
        self.sync_btn.pack(side="left")
        ttk.Button(bar, text="刷新存档", command=self.reload).pack(side="left", padx=8)
        ttk.Checkbutton(bar, text="自动同步", variable=self.auto, command=self.toggle).pack(
            side="left", padx=6
        )
        ttk.Spinbox(
            bar, from_=5, to=600, width=4, textvariable=self.interval, command=self.store
        ).pack(side="left")
        ttk.Label(bar, text="秒", style="Muted.TLabel").pack(side="left", padx=4)
        ttk.Label(bar, textvariable=self.summary, foreground=green).pack(side="right")

        body = ttk.PanedWindow(self.root, orient="horizontal")
        body.pack(fill="both", expand=True, padx=16)
        left = ttk.Frame(body, padding=(0, 0, 6, 0))
        right = ttk.Frame(body, padding=(8, 0, 0, 0))
        body.add(left, weight=4)
        body.add(right, weight=5)
        head = ttk.Frame(left)
        head.pack(fill="x", pady=(0, 8))
        ttk.Label(head, text="搜索仓库").pack(side="left")
        search = ttk.Entry(head, textvariable=self.search, width=13)
        search.pack(side="left", fill="x", expand=True, padx=8)
        self.search.trace_add("write", lambda *_: self._fill())
        ttk.Checkbutton(
            head, text="显示公共仓", variable=self.show_public, command=self._fill
        ).pack(side="right")
        self.tree = self._table(
            left, [("name", "仓库", 155), ("town", "据点", 125), ("status", "同步状态", 92)]
        )
        self.tree.bind("<<TreeviewSelect>>", self._preview)
        self.tree.tag_configure(
            "region",
            foreground=green,
            background="#e7efec",
            font=("Microsoft YaHei UI", 10, "bold"),
        )
        for tag, color in COLORS.items():
            self.tree.tag_configure(tag, foreground=color)
        ttk.Label(left, textvariable=self.status, style="Muted.TLabel").pack(anchor="w", pady=7)

        title = ttk.Frame(right)
        title.pack(fill="x")
        self.selected_btn = ttk.Button(
            title,
            text="同步选中",
            style="Primary.TButton",
            command=lambda: self.sync(True, selected=True),
        )
        self.selected_btn.pack(side="right")
        ttk.Label(title, textvariable=self.heading, style="Title.TLabel").pack(
            side="left", fill="x", expand=True
        )
        ttk.Label(right, textvariable=self.details, style="Muted.TLabel", justify="left").pack(
            anchor="w", pady=5
        )
        self.reason = ttk.Label(
            right, textvariable=self.message, foreground=green, wraplength=self.px(435)
        )
        self.reason.pack(fill="x", pady=(0, 8))
        self.tabs = ttk.Notebook(right)
        self.tabs.pack(fill="both", expand=True)
        stock = ttk.Frame(self.tabs)
        self.tabs.add(stock, text="有货物品")
        self.stock = self._table(
            stock, [("name", "物品", 245), ("unit", "包装", 64), ("qty", "数量", 64)]
        )
        self.stock.column("qty", anchor="e")
        self.preview = ScrolledText(
            self.tabs,
            font=MONO,
            width=20,
            height=6,
            relief="flat",
            padx=10,
            pady=8,
            wrap="word",
            state="disabled",
        )
        self.tabs.add(self.preview.frame, text="导入原文")
        self.log = ScrolledText(
            self.tabs,
            font=FONT,
            width=20,
            height=6,
            relief="flat",
            padx=10,
            pady=8,
            wrap="word",
            state="disabled",
        )
        self.tabs.add(self.log.frame, text="同步记录")
        for tag, color in COLORS.items():
            self.log.tag_configure(tag, foreground=color)
        tools = ttk.Frame(right)
        tools.pack(fill="x", pady=8)
        ttk.Button(tools, text="复制选中", command=lambda: self.copy(False)).pack(side="left")
        ttk.Button(tools, text="复制列表", command=lambda: self.copy(True)).pack(
            side="left", padx=6
        )
        ttk.Button(tools, text="全部重传", command=lambda: self.sync(True)).pack(side="right")
        ttk.Label(
            self.root,
            textvariable=self.notice,
            style="Muted.TLabel",
            anchor="w",
            padding=(16, 4, 16, 10),
        ).pack(fill="x")
        self._preview()

    def px(self, n):
        return round(n * self.root.winfo_fpixels("1i") / 96)

    def _table(self, parent, cols):
        container = ttk.Frame(parent)
        container.pack(fill="both", expand=True)
        tree = ttk.Treeview(container, columns=[c[0] for c in cols], show="headings", height=5)
        for key, caption, width in cols:
            tree.heading(key, text=caption, anchor="w")
            tree.column(key, width=self.px(width), minwidth=self.px(48))
        scroll = ttk.Scrollbar(container, command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        tree.pack(fill="both", expand=True)
        return tree

    def settings(self):
        if self.busy:
            return
        win = tk.Toplevel(self.root)
        win.title("连接设置")
        win.transient(self.root)
        win.grab_set()
        win.resizable(True, False)
        frame = ttk.Frame(win, padding=20)
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(1, weight=1)
        for j, (title, field) in enumerate(
            [("站点地址", self.server), ("设备令牌", self.token), ("存档目录", self.save_dir)]
        ):
            ttk.Label(frame, text=title).grid(row=j, column=0, sticky="w", padx=(0, 10))
            ttk.Entry(frame, textvariable=field, width=44, show="•" if j == 1 else "").grid(
                row=j, column=1, sticky="ew", pady=5
            )
        tools = ttk.Frame(frame)
        tools.grid(row=3, column=1, sticky="w")
        ttk.Button(tools, text="选择目录", command=self.browse).pack(side="left")
        ttk.Button(tools, text="自动查找", command=self.discover).pack(side="left", padx=6)
        ttk.Checkbutton(frame, text="同步公共仓库（仅管理员）", variable=self.include_public).grid(
            row=4, column=1, sticky="w", pady=12
        )
        buttons = ttk.Frame(frame)
        buttons.grid(row=5, column=1, sticky="e")

        def close(test=False):
            self.store()
            win.destroy()
            if test:
                self.test()

        win.protocol("WM_DELETE_WINDOW", close)
        ttk.Button(buttons, text="保存并测试", command=lambda: close(True)).pack(
            side="left", padx=6
        )
        ttk.Button(buttons, text="保存", style="Primary.TButton", command=close).pack(side="left")

    # ---------- 工具 ----------
    def write(self, message, tag="info"):
        self.notice.set(message)
        self.log.configure(state="normal")
        self.log.insert("end", time.strftime("[%H:%M:%S] ") + message + "\n", tag)
        self.log.see("end")
        self.log.configure(state="disabled")

    def store(self):
        try:
            interval = max(5, int(self.interval.get()))
        except (tk.TclError, ValueError):
            interval = 15
        if (
            self.server.get().strip(),
            self.token.get().strip(),
            self.save_dir.get().strip(),
            bool(self.include_public.get()),
        ) != tuple(self.cfg[k] for k in ("server", "token", "save_dir", "include_public")):
            self.synced_sig = None
            self.results.clear()
            self.summary.set("等待同步")
            self._fill()
        self.endpoint.set(self.server.get().strip() or "请配置站点")
        self.cfg.update(
            server=self.server.get().strip(),
            token=self.token.get().strip(),
            save_dir=self.save_dir.get().strip(),
            auto=bool(self.auto.get()),
            include_public=bool(self.include_public.get()),
            interval=interval,
        )
        config.save(self.cfg)
        self.next_check = 0

    def background(self, fn):
        if self.busy:
            self.write("上一项操作仍在进行", "skipped")
            return
        self.busy = True
        self.sync_btn.configure(state="disabled")
        self.selected_btn.configure(state="disabled")

        def work():
            try:
                fn()
            except AuthError as e:
                self.events.put(("auth", e.detail))
            except (ApiError, ValueError, OSError, save.SaveError) as e:
                self.events.put(("log", (f"出错：{e}", "failed")))
            except Exception as e:  # noqa: BLE001 后台线程的意外错误也要显示
                self.events.put(("log", (f"意外错误：{e!r}", "failed")))
            finally:
                self.events.put(("idle", None))

        threading.Thread(target=work, daemon=True).start()

    def _pump(self):
        while True:
            try:
                kind, value = self.events.get_nowait()
            except queue.Empty:
                break
            if kind == "confirm_create":
                prompt, reply = value
                approved = False
                try:
                    approved = messagebox.askyesno(
                        "确认新建仓库", prompt, default="no", parent=self.root
                    )
                finally:
                    reply.put(approved)
            elif kind == "log":
                self.write(*value)
            elif kind == "report":
                results, summary = value
                self.results.update(results)
                self.summary.set(summary)
                self._fill()
            elif kind == "idle":
                self.busy = False
                self.sync_btn.configure(state="normal")
                self._preview()
            elif kind == "piles":
                keys = {text.pile_key(sp) for sp in self._selected()}
                self.tree.delete(*self.tree.get_children())
                self.piles = value
                self._fill()
                selected = [str(i) for i in self.view if text.pile_key(self.piles[i]) in keys]
                if selected:
                    self.tree.selection_set(selected)
                    self._preview()
            elif kind == "auth":
                self.auto.set(False)
                self.store()
                self.write(f"设备令牌无效或已撤销（{value}），自动同步已停止。", "failed")
                messagebox.showwarning("需要重新授权", "请在网站「设备」中重新授权，并粘贴新令牌。")
        self.root.after(200, self._pump)

    def toggle(self):
        self.synced_sig = None
        self.store()
        self.write("自动同步已" + ("开启" if self.auto.get() else "关闭"))

    # ---------- 存档 ----------
    def browse(self):
        folder = filedialog.askdirectory(title="选择 Foxhole 存档目录（SaveGames）")
        if folder:
            self.save_dir.set(folder)
            self.store()
            self.reload()

    def discover(self):
        self.save_dir.set("")
        self.store()
        self.reload()

    def _read(self):
        files = save.find_saves(self.cfg["save_dir"] or None)
        if not files:
            raise save.SaveError("没找到 Foxhole 存档，请确认游戏登录过，或手动选择目录")
        piles, warnings = save.read_stockpiles(files)
        for w in warnings:
            self.events.put(("log", (w, "skipped")))
        return files, piles

    def reload(self):
        def job():
            files, piles = self._read()
            self.events.put(("piles", piles))
            msg = f"读取 {len(files)} 个存档，{len(piles)} 个仓库"
            if not piles:
                msg += "。请在游戏地图上 pin 住仓库并打开一次库存界面"
            self.events.put(("log", (msg, "info")))

        self.store()
        self.background(job)

    def _fill(self):
        prior = {text.pile_key(sp) for sp in self._selected()}
        self.tree.delete(*self.tree.get_children())
        self.view = []
        groups = {}
        query = self.search.get().strip().casefold()
        for i, sp in enumerate(self.piles):
            if text.is_public(sp) and not self.show_public.get():
                continue
            if query and query not in text.label(sp).casefold():
                continue
            groups.setdefault(text.identity(sp)["region"], []).append(i)
        for region, ids in groups.items():
            self.tree.insert(
                "",
                "end",
                iid=f"region-{ids[0]}",
                values=(region, "", f"{len(ids)} 个仓"),
                tags=("region",),
            )
            for i in ids:
                sp = self.piles[i]
                ident = text.identity(sp)
                self.view.append(i)
                result = self.results.get((text.pile_key(sp), text.signature(sp)))
                state = result.status if result else "empty" if not text.total(sp) else "pending"
                name = ident["name"] or "公共库存"
                self.tree.insert(
                    "",
                    "end",
                    iid=str(i),
                    values=(name, ident["town"], STATES[state]),
                    tags=(state,),
                )
                if text.pile_key(sp) in prior:
                    self.tree.selection_add(str(i))
        if self.view and not self.tree.selection():
            self.tree.selection_set(str(self.view[0]))
        self.status.set(f"显示 {len(self.view)} / {len(self.piles)} 个仓库  ·  可按住 Ctrl 多选")
        self._preview()

    def _selected(self):
        return [
            self.piles[int(x)]
            for x in self.tree.selection()
            if x.isdecimal() and int(x) < len(self.piles)
        ]

    def _preview(self, _event=None):
        chosen = self._selected()
        self.stock.delete(*self.stock.get_children())
        self.preview.configure(state="normal")
        self.preview.delete("1.0", "end")
        self.selected_btn.configure(state="normal" if chosen and not self.busy else "disabled")
        self.heading.set("选择仓库")
        self.details.set("按仓库名、地区或据点搜索")
        self.message.set("没有可预览的仓库")
        self.reason.configure(foreground="#116453")
        if chosen:
            self.preview.insert("1.0", "\n\n".join(text.game_text(sp) for sp in chosen))
            sp = chosen[0]
            ident = text.identity(sp)
            self.heading.set(
                (ident["name"] or "公共库存") if len(chosen) == 1 else f"已选 {len(chosen)} 个仓库"
            )
            when = text.observed_at(sp)
            stamp = when.astimezone().strftime("%m/%d %H:%M:%S") if when else "未知"
            self.details.set(
                f"{ident['region']} / {ident['town']} / {ident['structure']}\n存档更新（本地） {stamp}"
                if len(chosen) == 1
                else "下方为所选仓库合计，复制时按仓库分段"
            )
            result = self.results.get((text.pile_key(sp), text.signature(sp)))
            if result and len(chosen) == 1:
                self.message.set(STATES[result.status] + "  ·  " + result.message)
                self.reason.configure(foreground=COLORS[result.status])
            else:
                self.message.set(
                    "等待同步核对站点"
                    if any(text.total(p) for p in chosen)
                    else "空仓 · 匹配已有仓库后将同步为零"
                )
            totals = {}
            for pile in chosen:
                for group in text.body(pile)[0]:
                    for name, qty in group:
                        if qty:
                            totals[name] = totals.get(name, 0) + qty
            for name, qty in sorted(totals.items(), key=lambda x: -x[1]):
                self.stock.insert(
                    "",
                    "end",
                    values=(
                        name.removesuffix(text.CRATE),
                        "箱装" if name.endswith(text.CRATE) else "散装",
                        f"{qty:,}",
                    ),
                )
        self.tabs.tab(0, text=f"有货物品  {len(self.stock.get_children())}")
        self.preview.configure(state="disabled")

    def copy(self, everything):
        chosen = [self.piles[i] for i in self.view] if everything else self._selected()
        if not chosen:
            self.write("没有选择仓库", "skipped")
            return
        self.root.clipboard_clear()
        self.root.clipboard_append("\n\n".join(text.game_text(sp) for sp in chosen))
        self.write(f"已复制 {len(chosen)} 个仓库的库存文本，可在网站「批量导入」粘贴")

    # ---------- 网络 ----------
    def test(self):
        self.store()

        def job():
            me = Client(self.cfg["server"], self.cfg["token"]).me()
            role = {"admin": "管理员", "super_admin": "超级管理员"}.get(me["role"], "成员")
            self.events.put(
                ("log", ("连接成功：{}（{}）".format(me["game_name"], role), "created"))
            )

        self.background(job)

    def sync(self, force, selected=False):
        if self.busy:
            return
        keys = {text.pile_key(sp) for sp in self._selected()} if selected else None
        if selected and not keys:
            return
        self.notice.set("正在核对站点仓库…")
        self.store()
        cfg = dict(self.cfg)

        def confirm_create(header):
            path = " / ".join(header[k] for k in ("region", "town", "structure", "name"))
            access = {"Private": "私有", "Reserve": "储备", "Public": "公共"}.get(
                header.get("access"), "私有"
            )
            prompt = f"这是新仓库，要建立吗？\n\n{cfg['server']}\n{path}（{access}）\n\n请确认不是已删除的旧仓库。"
            reply = queue.Queue(maxsize=1)
            self.events.put(("confirm_create", (prompt, reply)))
            return reply.get()

        def job():
            client = Client(cfg["server"], cfg["token"])
            files, piles = self._read()
            sig = save.files_signature(files)
            self.events.put(("piles", piles))
            if keys is not None:
                piles = [sp for sp in piles if text.pile_key(sp) in keys]
                if len(piles) != len(keys):
                    raise ValueError("所选仓库已变化，请刷新并重新选择")
            state = config.load_state(client.base)
            try:
                report = Syncer(
                    client, state, cfg["include_public"], confirm_create=confirm_create
                ).run(piles, force)
            finally:
                config.save_state(client.base, state)
            by_label = {r.label: r for r in report.results}
            results = {
                (text.pile_key(sp), text.signature(sp)): by_label[text.label(sp)] for sp in piles
            }
            self.events.put(("report", (results, report.summary())))
            for r in report.results:
                self.events.put(("log", (f"{STATES[r.status]}  {r.label}  {r.message}", r.status)))
            self.events.put(("log", (report.summary(), "info")))
            if keys is None:
                self.synced_sig = sig

        self.background(job)

    def _tick(self):
        """自动同步：按间隔检查存档文件的修改时间和大小，变化后同步。"""
        now = time.monotonic()
        if self.auto.get() and not self.busy and now >= self.next_check:
            self.next_check = now + max(5, self.cfg["interval"])
            files = save.find_saves(self.cfg["save_dir"] or None)
            if save.files_signature(files) != self.synced_sig:
                self.write("存档有变化，开始同步")
                self.sync(False)
        self.root.after(1000, self._tick)


def run():
    try:
        from ctypes import windll

        windll.shcore.SetProcessDpiAwareness(1)
    except (ImportError, AttributeError, OSError):
        pass
    root = tk.Tk()
    App(root)
    root.mainloop()
