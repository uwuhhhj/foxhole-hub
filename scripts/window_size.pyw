"""Windows window size switcher. Run with pythonw scripts/window_size.pyw."""

import ctypes as c
import os
import sys
import tkinter as tk
from ctypes import wintypes as w
from pathlib import Path
from tkinter import messagebox, ttk

user = c.WinDLL("user32", use_last_error=True)
if getattr(sys, "frozen", False):
    settings = Path(os.environ["LOCALAPPDATA"]) / "WindowSize" / "window-size.txt"
else:
    settings = Path(__file__).resolve().parents[1] / ".local" / "window-size.txt"


class Placement(c.Structure):
    _fields_ = [
        ("length", w.UINT),
        ("flags", w.UINT),
        ("showCmd", w.UINT),
        ("minPosition", w.POINT),
        ("maxPosition", w.POINT),
        ("normalPosition", w.RECT),
    ]


def api(name, result, *args):
    fn = getattr(user, name)
    fn.restype, fn.argtypes = result, args
    return fn


Callback = c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
enumerate_windows = api("EnumWindows", w.BOOL, Callback, w.LPARAM)
visible = api("IsWindowVisible", w.BOOL, w.HWND)
title = api("GetWindowTextW", c.c_int, w.HWND, w.LPWSTR, c.c_int)
owner = api("GetWindowThreadProcessId", w.DWORD, w.HWND, c.POINTER(w.DWORD))
foreground = api("GetForegroundWindow", w.HWND)
key_state = api("GetAsyncKeyState", c.c_short, c.c_int)
client = api("GetClientRect", w.BOOL, w.HWND, c.POINTER(w.RECT))
outer = api("GetWindowRect", w.BOOL, w.HWND, c.POINTER(w.RECT))
placement = api("GetWindowPlacement", w.BOOL, w.HWND, c.POINTER(Placement))
restore = api("SetWindowPlacement", w.BOOL, w.HWND, c.POINTER(Placement))
resize = api("SetWindowPos", w.BOOL, w.HWND, w.HWND, c.c_int, c.c_int, c.c_int, c.c_int, w.UINT)
show = api("ShowWindow", w.BOOL, w.HWND, c.c_int)
hung = api("IsHungAppWindow", w.BOOL, w.HWND)


def identity(hwnd):
    pid = w.DWORD()
    thread = owner(hwnd, c.byref(pid))
    return hwnd, pid.value, thread


def windows():
    found = {}

    @Callback
    def collect(hwnd, _):
        buf = c.create_unicode_buffer(512)
        if visible(hwnd) and title(hwnd, buf, len(buf)):
            target = identity(hwnd)
            if target[1] != os.getpid():
                found[f"0x{hwnd:08X}    {buf.value}"] = target
        return True

    enumerate_windows(collect, 0)
    return found


def check(result):
    if not result:
        raise c.WinError(c.get_last_error())


def size(hwnd, getter=client):
    rect = w.RECT()
    check(getter(hwnd, c.byref(rect)))
    return rect.right - rect.left, rect.bottom - rect.top


def describe(pair):
    return f"{pair[0]} × {pair[1]}"


class Switch:
    def __init__(self, target):
        self.target = target
        self.hwnd = target[0]
        self.saved = None

    def alive(self):
        return self.target == identity(self.hwnd)

    def change(self, desired):
        h = self.hwnd
        if not self.alive():
            raise ValueError("目标窗口已关闭，请刷新后重新选择。")
        if hung(h):
            raise ValueError("目标窗口暂时无响应，请稍后重试。")
        if desired is None:
            if self.saved is None:
                return "还没有切换尺寸。"
            check(restore(h, c.byref(self.saved)))
            self.saved = None
            return "已恢复原窗口。"

        state = Placement(length=c.sizeof(Placement))
        check(placement(h, c.byref(state)))
        if self.saved is None:
            self.saved = state
        if state.showCmd != 1:
            show(h, 9)  # SW_RESTORE
        # Account for borders, caption and menus using actual pixel measurements.
        for _ in range(2):
            cw, ch = size(h)
            if (cw, ch) == desired:
                break
            ow, oh = size(h, outer)
            flags = 0x02 | 0x04 | 0x10  # keep position, Z order and focus
            check(resize(h, None, 0, 0, desired[0] + ow - cw, desired[1] + oh - ch, flags))
        if size(h) != desired:
            return "窗口限制了尺寸，当前为 " + describe(size(h))
        return "已切换至 " + describe(desired)


def hotkey():
    def down(vk):
        return key_state(vk) < 0

    if any(map(down, (0x11, 0x12, 0x5B, 0x5C))):  # Ctrl, Alt, Win
        return None
    if down(0x6D) or (down(0xBD) and not down(0x10)):
        return "apply"
    if down(0x6B) or down(0xBB):  # numpad + or main =/+ with or without Shift
        return "restore"
    return None


class App:
    def __init__(self, root):
        self.root = root
        self.switch = self.pressed = None
        root.title("窗口尺寸切换")
        root.resizable(False, False)
        root.protocol("WM_DELETE_WINDOW", self.close)
        box = ttk.Frame(root, padding=18)
        box.pack()
        ttk.Label(box, text="目标窗口    HWND / 标题").grid(sticky="w")
        self.combo = ttk.Combobox(box, width=52, state="readonly")
        self.combo.grid(row=1, column=0, sticky="ew", pady=6)
        self.combo.bind("<<ComboboxSelected>>", self.select)
        self.refresh_btn = ttk.Button(box, text="刷新", command=self.refresh)
        self.refresh_btn.grid(row=1, column=1, padx=(8, 0))
        self.info = ttk.Label(box, text="请选择窗口")
        self.info.grid(columnspan=2, sticky="w")
        row = ttk.Frame(box)
        row.grid(columnspan=2, sticky="w", pady=16)
        try:
            width, height = settings.read_text(encoding="utf8").split()
        except OSError, ValueError:
            width, height = "1280", "720"
        self.fields = []
        for label, value in (("自定义宽度", width), ("高度", height)):
            ttk.Label(row, text=label).pack(side="left")
            entry = ttk.Entry(row, width=8)
            entry.insert(0, value)
            entry.pack(side="left", padx=8)
            self.fields.append(entry)
        ttk.Label(row, text="像素").pack(side="left")
        actions = ttk.Frame(box)
        actions.grid(columnspan=2, sticky="ew")
        for label, cmd in (("−  切换尺寸", "apply"), ("+  恢复原窗口", "restore")):
            ttk.Button(actions, text=label, command=lambda action=cmd: self.run(action)).pack(
                side="left", expand=True, fill="x"
            )
        ttk.Label(box, text="快捷键仅在目标窗口位于前台时生效，支持小键盘和主键盘 −、= / +。").grid(
            columnspan=2, sticky="w", pady=(14, 4)
        )
        self.status = ttk.Label(box, foreground="#185980", wraplength=450)
        self.status.grid(columnspan=2, sticky="w")
        self.refresh()
        self.poll()

    def refresh(self):
        self.targets = windows()
        self.combo.configure(values=list(self.targets))
        self.combo.set("")
        self.switch = None
        self.info.configure(text="请选择窗口")
        self.status.configure(text="首次切换时记录原尺寸、位置和最大化状态。")

    def select(self, event):
        self.switch = Switch(self.targets[self.combo.get()])
        self.update_info()

    def update_info(self):
        active = self.switch and self.switch.saved is not None
        self.combo.configure(state="disabled" if active else "readonly")
        self.refresh_btn.configure(state="disabled" if active else "normal")
        if self.switch:
            self.info.configure(text="当前客户区    " + describe(size(self.switch.hwnd)))

    def run(self, action):
        if not self.switch:
            self.status.configure(text="请先选择目标窗口。")
            return
        try:
            desired = None
            if action == "apply":
                values = [field.get().strip() for field in self.fields]
                if not all(v.isdecimal() and len(v) <= 5 and 1 <= int(v) <= 32768 for v in values):
                    raise ValueError("宽度和高度请输入 1 到 32768 的整数。")
                desired = tuple(map(int, values))
            result = self.switch.change(desired)
            if desired:
                try:
                    settings.parent.mkdir(exist_ok=True)
                    settings.write_text(" ".join(values), encoding="utf8")
                except OSError:
                    result += "（未能保存偏好）"
            self.status.configure(text=result)
        except (ValueError, OSError) as exc:
            self.status.configure(text=str(exc))
        self.sync()

    def sync(self):
        if self.switch and not self.switch.alive():
            self.refresh()
            self.status.configure(text="目标已关闭，请重新选择。")
        elif self.switch:
            try:
                self.update_info()
            except OSError as exc:
                self.status.configure(text=str(exc))

    def poll(self):
        key = hotkey()
        previous, self.pressed = self.pressed, key
        if self.switch and key and key != previous and foreground() == self.switch.hwnd:
            self.run(key)
        self.root.after(20, self.poll)

    def monitor(self):
        self.sync()
        self.root.after(500, self.monitor)

    def close(self):
        if self.switch and self.switch.saved and self.switch.alive():
            try:
                self.switch.change(None)
            except (OSError, ValueError) as exc:
                if not messagebox.askyesno("恢复失败", f"{exc}\n仍然退出？"):
                    return
        self.root.destroy()


if __name__ == "__main__":
    if hasattr(user, "SetProcessDpiAwarenessContext"):
        user.SetProcessDpiAwarenessContext(c.c_void_p(-4))
    root = tk.Tk()
    app = App(root)
    app.monitor()
    root.mainloop()
