# -*- coding: utf-8 -*-
"""检测并关闭 Photoshop 的模态错误提示框。

背景：PS 的某些原生错误（例如「不能完成命令，因为最初的定界矩形是空的」）
由 C++ 层弹出，ExtendScript 的 try/catch 捕获不到。一旦出现，PS 主窗口会被
禁用，之后所有 COM 调用都会返回 RPC_E_CALL_REJECTED（应用程序正在使用中），
通道彻底卡死。因此需要在调用失败时主动清理。

安全约束：只点击「确定 / OK」这类纯确认按钮，绝不触碰
「保存 / 覆盖 / 删除 / 是」等有副作用的按钮。
"""
import subprocess

import win32con
import win32gui
import win32process

SAFE_BUTTONS = {"确定", "ok", "OK", "close", "关闭"}
# 2026-12-13 厅长（匹配颜色面板卡死）：调整类对话框（匹配颜色 / 曲线 / 色阶…）默认会**改图**，
# 一律优先点「取消」，只有没有取消按钮时才退回安全确认按钮。
CANCEL_BUTTONS = {"取消", "cancel", "Cancel", "Cancel "}
# 2026-12-13：PS 的 Camera Raw 滤镜窗口（CameraRaw_WindowClass）没有标准 Button 子控件，
# 一旦弹出会禁用主窗口、COM 全部 RPC_E_CALL_REJECTED（网页端出图就卡死）→ 直接 WM_CLOSE（=取消滤镜）。
CLOSE_CLASSES = ("CameraRaw",)


_PIDS_CACHE = None


def ps_pids(cached=True):
    """通过 tasklist 取 Photoshop 进程 PID 集合（进程不变则缓存）。"""
    global _PIDS_CACHE
    if cached and _PIDS_CACHE:
        return _PIDS_CACHE
    try:
        out = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq Photoshop.exe", "/FO", "CSV", "/NH"],
            capture_output=True, text=True,
        ).stdout.strip()
    except Exception:  # noqa: BLE001
        return set()
    pids = set()
    for line in out.splitlines():
        parts = [p.strip('"') for p in line.split('","')]
        if len(parts) >= 2 and parts[0].lower().startswith("photoshop"):
            try:
                pids.add(int(parts[1]))
            except ValueError:
                pass
    if pids:
        _PIDS_CACHE = pids
    return pids


def find_dialogs(pids=None):
    """返回 Photoshop 的 PSDialogBox 句柄列表。"""
    if pids is None:
        pids = ps_pids()
    if not pids:
        return []
    dialogs = []

    def cb(hwnd, _):
        try:
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            cls = win32gui.GetClassName(hwnd)
            # 2026-12-13：除了标准 PSDialogBox，PS 的调整类面板（匹配颜色 / 曲线 / 色阶…）
            # 类名不一定是 PSDialogBox → 凡是类名带 Dialog 的 PS 窗口都收进来。
            if pid in pids and ("PSDialogBox" == cls or "Dialog" in cls
                                or any(k.lower() in cls.lower() for k in CLOSE_CLASSES)):
                if win32gui.IsWindowVisible(hwnd):
                    dialogs.append(hwnd)
        except Exception:  # noqa: BLE001
            pass
        return True

    win32gui.EnumWindows(cb, None)
    return dialogs


def dialog_text(hwnd):
    """读取对话框正文文本（Static 控件）。"""
    texts = []

    def cb(h, _):
        try:
            if win32gui.GetClassName(h) == "Static":
                t = win32gui.GetWindowText(h)
                if t:
                    texts.append(t)
        except Exception:  # noqa: BLE001
            pass
        return True

    win32gui.EnumChildWindows(hwnd, cb, None)
    return " ".join(texts)


def dismiss_safe(max_rounds=8, prefer_cancel=True):
    """关闭模态对话框，返回 (关闭数量, 消息列表)。

    prefer_cancel=True（默认）：有「取消」先点取消（调整类面板不改图），
    没有取消才点「确定/OK/关闭」。
    """
    closed = 0
    messages = []
    for _ in range(max_rounds):
        dialogs = find_dialogs()
        if not dialogs:
            break
        progressed = False
        for d in dialogs:
            msg = dialog_text(d)
            buttons = []

            def cb(h, _):
                try:
                    if win32gui.GetClassName(h) == "Button":
                        t = win32gui.GetWindowText(h)
                        if t:
                            buttons.append((h, t))
                except Exception:  # noqa: BLE001
                    pass
                return True

            win32gui.EnumChildWindows(d, cb, None)
            _cls = win32gui.GetClassName(d)
            if any(k.lower() in _cls.lower() for k in CLOSE_CLASSES):
                win32gui.PostMessage(d, win32con.WM_CLOSE, 0, 0)
                closed += 1
                progressed = True
                messages.append("关闭窗口 %s" % _cls)
                continue
            _hit = None
            if prefer_cancel:
                for h, text in buttons:
                    if text.strip() in CANCEL_BUTTONS:
                        _hit = h
                        break
            if _hit is None:
                for h, text in buttons:
                    if text.strip() in SAFE_BUTTONS:
                        _hit = h
                        break
            if _hit is not None:
                win32gui.SendMessage(_hit, win32con.BM_CLICK, 0, 0)
                closed += 1
                progressed = True
                if msg:
                    messages.append(msg)
        if not progressed:
            break
    return closed, messages


if __name__ == "__main__":
    n, msgs = dismiss_safe()
    print("关闭 %d 个对话框" % n)
    for m in msgs:
        print("  -", m)
