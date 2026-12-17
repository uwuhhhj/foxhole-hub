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
        root.geometry("1100x720")
        root.minsize(900, 560)
        root.option_add("*Font", FONT)
        self.server = tk.StringVar(value=self.cfg["server"])
        self.token = tk.StringVar(value=self.cfg["token"])
        self.save_dir = tk.StringVar(value=self.cfg["save_dir"])
        self.auto = tk.BooleanVar(value=self.cfg["auto"])
        self.include_public = tk.BooleanVar(value=self.cfg["include_public"])
        self.show_public = tk.BooleanVar(value=False)
        self.interval = tk.IntVar(value=self.cfg["interval"])
        self.status = tk.StringVar(value="")
        self._layout()
        self.root.after(100, self.reload)
        self.root.after(200, self._pump)
        self.root.after(1000, self._tick)

    # ---------- 布局 ----------
    def _layout(self):
        pad = {"padx": 6, "pady": 4}
        top = ttk.Frame(self.root)
        top.pack(fill="x", **pad)
        ttk.Label(top, text="站点").grid(row=0, column=0, sticky="w")
        ttk.Entry(top, textvariable=self.server, width=36).grid(row=0, column=1, sticky="we")
        ttk.Label(top, text="设备令牌").grid(row=0, column=2, sticky="w", padx=(10, 0))
        ttk.Entry(top, textvariable=self.token, width=36, show="•").grid(
            row=0, column=3, sticky="we"
        )
        ttk.Button(top, text="保存", command=self.store).grid(row=0, column=4, padx=4)
        ttk.Button(top, text="测试连接", command=self.test).grid(row=0, column=5)
        ttk.Label(top, text="存档目录").grid(row=1, column=0, sticky="w")
        ttk.Entry(top, textvariable=self.save_dir, width=36).grid(row=1, column=1, sticky="we")
        row = ttk.Frame(top)
        row.grid(row=1, column=2, columnspan=4, sticky="w", padx=(10, 0))
        ttk.Button(row, text="浏览…", command=self.browse).pack(side="left")
        ttk.Button(row, text="自动查找", command=self.discover).pack(side="left", padx=4)
        ttk.Button(row, text="刷新存档", command=self.reload).pack(side="left")
        top.columnconfigure(1, weight=1)
        top.columnconfigure(3, weight=1)

        bar = ttk.Frame(self.root)
        bar.pack(fill="x", **pad)
        ttk.Button(bar, text="立即同步", command=lambda: self.sync(False)).pack(side="left")
        ttk.Button(bar, text="全部重传", command=lambda: self.sync(True)).pack(side="left", padx=4)
        ttk.Checkbutton(bar, text="自动同步", variable=self.auto, command=self.toggle).pack(
            side="left", padx=(12, 0)
        )
        ttk.Label(bar, text="每").pack(side="left", padx=(8, 0))
        ttk.Spinbox(
            bar, from_=5, to=600, width=5, textvariable=self.interval, command=self.store
        ).pack(side="left")
        ttk.Label(bar, text="秒检查存档").pack(side="left")
        ttk.Checkbutton(
            bar,
            text="同步公共仓库（仅管理员）",
            variable=self.include_public,
            command=self.store,
        ).pack(side="left", padx=(12, 0))
        ttk.Label(bar, textvariable=self.status, foreground="#646a73").pack(side="right")

        body = ttk.PanedWindow(self.root, orient="horizontal")
        body.pack(fill="both", expand=True, **pad)
        left = ttk.Frame(body)
        body.add(left, weight=2)
        head = ttk.Frame(left)
        head.pack(fill="x")
        ttk.Checkbutton(
            head, text="显示公共仓库", variable=self.show_public, command=self._fill
        ).pack(side="left")
        ttk.Button(head, text="复制选中文本", command=lambda: self.copy(False)).pack(side="right")
        ttk.Button(head, text="复制全部", command=lambda: self.copy(True)).pack(
            side="right", padx=4
        )
        self.listbox = tk.Listbox(left, selectmode="extended", activestyle="none")
        self.listbox.pack(fill="both", expand=True)
        self.listbox.bind("<<ListboxSelect>>", self._preview)
        right = ttk.PanedWindow(body, orient="vertical")
        body.add(right, weight=3)
        self.preview = ScrolledText(right, font=MONO, height=12, wrap="none")
        right.add(self.preview, weight=2)
        self.log = ScrolledText(right, font=FONT, height=10, state="disabled")
        for tag, color in COLORS.items():
            self.log.tag_configure(tag, foreground=color)
        right.add(self.log, weight=1)

    # ---------- 工具 ----------
    def write(self, message, tag="info"):
        self.log.configure(state="normal")
        self.log.insert("end", time.strftime("[%H:%M:%S] ") + message + "\n", tag)
        self.log.see("end")
        self.log.configure(state="disabled")

    def store(self):
        try:
            interval = max(5, int(self.interval.get()))
        except (tk.TclError, ValueError):
            interval = 15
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
            elif kind == "idle":
                self.busy = False
            elif kind == "piles":
                self.piles = value
                self._fill()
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
        self.listbox.delete(0, "end")
        show = self.show_public.get()
        self.view = [i for i, sp in enumerate(self.piles) if show or not text.is_public(sp)]
        for i in self.view:
            sp = self.piles[i]
            mark = "  [公共]" if text.is_public(sp) else ""
            self.listbox.insert("end", text.label(sp) + mark)
        hidden = len(self.piles) - len(self.view)
        self.status.set(f"{len(self.view)} 个仓库" + (f" · 隐藏公共 {hidden}" if hidden else ""))

    def _selected(self):
        return [self.piles[self.view[i]] for i in self.listbox.curselection()]

    def _preview(self, _event=None):
        chosen = self._selected()
        self.preview.delete("1.0", "end")
        if chosen:
            self.preview.insert("1.0", "\n\n".join(text.game_text(sp) for sp in chosen))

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
            role = "管理员" if me["role"] == "admin" else "成员"
            self.events.put(
                ("log", ("连接成功：{}（{}）".format(me["game_name"], role), "created"))
            )

        self.background(job)

    def sync(self, force):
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
            state = config.load_state(client.base)
            try:
                report = Syncer(
                    client, state, cfg["include_public"], confirm_create=confirm_create
                ).run(piles, force)
            finally:
                config.save_state(client.base, state)
            for r in report.results:
                if r.status != "unchanged" or force:
                    msg = f"{r.label} {r.message}"
                    self.events.put(("log", (msg.strip(), r.status)))
            self.events.put(("log", (report.summary(), "info")))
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
