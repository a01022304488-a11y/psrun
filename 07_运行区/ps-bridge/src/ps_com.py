# -*- coding: utf-8 -*-
"""Photoshop COM 通信层。

通过 pywin32 连接本机 Adobe Photoshop 的 COM 接口（ProgID: Photoshop.Application），
把 bridge.jsx 注入 PS 的 ExtendScript 引擎，再以 __psRun(cmd, params) 统一入口调用。
"""
import json
import os
import time

import win32com.client
import pythoncom

BRIDGE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bridge.jsx")
PROG_ID = "Photoshop.Application"


class PSError(RuntimeError):
    pass


class PSCom(object):
    """与 Photoshop 的 COM 会话。"""

    def __init__(self, bridge_path=None):
        self.bridge_path = bridge_path or BRIDGE_PATH
        self._app = None
        self._bridge_loaded = False

    # ---------- connection ----------
    @property
    def app(self):
        if self._app is None:
            self.connect()
        return self._app

    def connect(self, wait_seconds=120):
        """连接 Photoshop；未运行时 COM 会自动把它拉起来（首次可能较久）。"""
        pythoncom.CoInitialize()
        deadline = time.time() + wait_seconds
        last_err = None
        while time.time() < deadline:
            try:
                self._app = win32com.client.dynamic.Dispatch(PROG_ID)
                _ = self._app.Version  # 探活
                return self._app
            except Exception as exc:  # noqa: BLE001
                last_err = exc
                # 2026-12-13：PS 被模态窗口/滤镜挡住时会报「消息筛选器显示应用程序正在使用中」，
                # 光等没用（窗口不会自己消失）→ 每轮先尝试关掉挡路的窗口再重试。
                try:
                    from ps_dialogs import dismiss_safe as _dismiss
                    _dismiss(max_rounds=2)
                except Exception:  # noqa: BLE001
                    pass
                time.sleep(3)
        raise PSError("无法连接 Photoshop：%s" % last_err)

    @property
    def version(self):
        try:
            return str(self.app.Version)
        except Exception:  # noqa: BLE001
            return "未知"

    def is_running(self):
        try:
            self.app
            return True
        except Exception:  # noqa: BLE001
            return False

    # ---------- bridge ----------
    def _eval_bridge_code(self):
        """返回「加载 bridge.jsx」的 ExtendScript 片段。

        Photoshop 的 DoJavaScript 每次调用都是全新作用域，全局状态不持久
        （实测 function / var / $.global 三种挂载方式跨调用均丢失），
        因此每次调用都必须把 bridge 一起加载。
        """
        path = self.bridge_path.replace("\\", "/")
        return 'var __b = new File(%s); if (!__b.exists) throw new Error("bridge.jsx 不存在: " + __b.fsName); $.evalFile(__b); ' % json.dumps(path)

    def ensure_bridge(self, force=False):
        """探测 bridge 是否可加载（因作用域不持久，实际加载发生在每次 call 内）。"""
        if self._bridge_loaded and not force:
            return
        probe = self._do_js(self._eval_bridge_code() + "typeof __psRun;")
        if str(probe).strip() != "function":
            raise PSError("bridge.jsx 加载失败，__psRun 类型为 %r" % (probe,))
        self._bridge_loaded = True

    def _do_js(self, code):
        # 前置抑制 PS 原生对话框：这类错误框由 PS 的 C++ 层弹出，
        # ExtendScript 的 try/catch 捕获不到，一旦出现会禁用主窗口并
        # 让后续所有 COM 调用返回 RPC_E_CALL_REJECTED（应用程序正在使用中），
        # 使通道彻底卡死。因此在每次调用最前面强制关闭交互对话框。
        # E199（2026-11-22 厅长「跑批量会受限」）：每段 JSX 前强制关模态框，批量出图不许弹窗
        # 2026-12-13 厅长（网页端出图被「匹配颜色」面板卡死）：
        # displayDialogs=NO 挡不住调整类**面板**，一旦弹出会禁用 PS 主窗口 →
        # 后续 COM 全部 RPC_E_CALL_REJECTED。每次调用前先把它关掉（优先点「取消」不改图）。
        try:
            from ps_dialogs import dismiss_safe as _dismiss
            _dismiss(max_rounds=3)
        except Exception:  # noqa: BLE001
            pass
        guarded = "try{app.displayDialogs=DialogModes.NO;}catch(e){}" + code
        # executionMode=1 表示 JavaScript
        try:
            return self.app.DoJavaScript(guarded, [], 1)
        except TypeError:
            return self.app.DoJavaScript(guarded)

    # ---------- call ----------
    def call(self, cmd, params=None):
        """调用 bridge 命令，返回解析后的 dict。"""
        payload = json.dumps(params or {}, ensure_ascii=False)
        code = self._eval_bridge_code() + "__psRun(%s, %s);" % (
            json.dumps(cmd), json.dumps(payload),
        )
        raw = self._do_js(code)
        if raw is None:
            raise PSError("命令 %s 无返回（可能 PS 正在处理对话框）" % cmd)
        text = raw if isinstance(raw, str) else str(raw)
        text = text.strip()
        if not text.startswith("{"):
            raise PSError("命令 %s 返回非 JSON：%s" % (cmd, text[:300]))
        try:
            data = json.loads(text)
        except ValueError as exc:
            raise PSError("命令 %s 返回无法解析：%s … (%s)" % (cmd, text[:300], exc))
        if not data.get("ok"):
            raise PSError("命令 %s 失败：%s" % (cmd, data.get("error")))
        return data

    # ---------- convenience ----------
    def doc_count(self):
        try:
            return int(self.app.Documents.Count)
        except Exception:  # noqa: BLE001
            return 0

    def info(self):
        return self.call("info")

    def tree(self, max_depth=8):
        return self.call("tree", {"max_depth": max_depth})

    def find(self, key):
        return self.call("find", {"key": key})

    def set_text(self, key, **kw):
        params = {"key": key}
        params.update(kw)
        return self.call("set_text", params)

    def replace_smart(self, key, image):
        return self.call("replace_smart", {"key": key, "image": image})

    def set_visible(self, key, visible):
        return self.call("set_visible", {"key": key, "visible": bool(visible)})

    def transform(self, key, percent=100, dx=0, dy=0, anchor="center"):
        return self.call("transform", {
            "key": key, "percent": percent, "dx": dx, "dy": dy, "anchor": anchor,
        })

    def transform_xy(self, key, percent_x=None, percent_y=None, dx=0, dy=0, anchor="center"):
        params = {"key": key, "dx": dx, "dy": dy, "anchor": anchor}
        if percent_x is not None:
            params["percent_x"] = percent_x
        if percent_y is not None:
            params["percent_y"] = percent_y
        return self.call("transform", params)

    def fit_to_box(self, key, box=None, from_layer=None, mode="cover", align="center", **extra):
        params = {"key": key, "mode": mode, "align": align}
        if box is not None:
            params["box"] = box
        if from_layer:
            params["from_layer"] = from_layer
        params.update(extra)
        return self.call("fit_to_box", params)

    def mask_info(self, key):
        return self.call("mask_info", {"key": key})

    def unlink_mask(self, key):
        return self.call("unlink_mask", {"key": key})

    def select(self, key):
        return self.call("select", {"key": key})

    def rename(self, key, name):
        return self.call("rename", {"key": key, "name": name})

    def duplicate(self, key, name=None):
        params = {"key": key}
        if name:
            params["name"] = name
        return self.call("duplicate", params)

    def place_image(self, image, name=None):
        params = {"image": image}
        if name:
            params["name"] = name
        return self.call("place_image", params)

    def export_batch(self, out_dir, specs, name=None, fmt="jpg", quality=100):
        params = {"out_dir": out_dir, "specs": specs, "fmt": fmt, "quality": quality}
        if name:
            params["name"] = name
        return self.call("export_batch", params)

    def run_jsx(self, code):
        return self.call("run_jsx", {"code": code})

    def list_documents(self):
        """列出 Photoshop 中所有已打开的文档（COM 集合为 1-based）。"""
        out = []
        try:
            count = int(self.app.Documents.Count)
            active_name = None
            try:
                active_name = str(self.app.ActiveDocument.Name)
            except Exception:  # noqa: BLE001
                pass
        except Exception:  # noqa: BLE001
            return out
        for i in range(1, count + 1):
            try:
                doc = self.app.Documents.Item(i)
                full = None
                try:
                    full = str(doc.FullName) if doc.FullName else None
                except Exception:  # noqa: BLE001
                    pass
                name = str(doc.Name)
                out.append({
                    "index": i,
                    "name": name,
                    "path": full,
                    "is_active": (name == active_name),
                })
            except Exception:  # noqa: BLE001
                pass
        return out

    def activate_document(self, name):
        """按名称把某个已打开文档设为活动文档。"""
        r = self.call("activate", {"name": name})
        return r.get("name")

    def open_file(self, path):
        return self.call("open", {"path": path})

    def export(self, out_path, fmt="jpg", quality=100, name=None):
        params = {"out_path": out_path, "fmt": fmt, "quality": quality}
        if name:
            params["name"] = name
        return self.call("export", params)

    def save_as(self, out_path, name=None):
        params = {"out_path": out_path}
        if name:
            params["name"] = name
        return self.call("save_as", params)

    def close(self, save=False, name=None):
        params = {"save": save}
        if name:
            params["name"] = name
        return self.call("close", params)

    def psd_path(self):
        """返回当前文档完整路径（未保存过则为 None）。"""
        try:
            p = self.app.ActiveDocument.FullName
            return str(p) if p else None
        except Exception:  # noqa: BLE001
            return None
