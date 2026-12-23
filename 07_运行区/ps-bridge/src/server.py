#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""ps-suite-mcp —— Adobe Photoshop 的 MCP 服务器（stdio / JSON-RPC 2.0）。

面向 PSD 模板套版（电商主图 / 详情页）：
  图层定位 → 智能对象替换 → 按固定窗口等比适配 → 文字替换 → 批量导出。

通过 pywin32 走 COM(ExtendScript) 驱动本机 Photoshop，不使用 UXP 插件。
除 pywin32 外无第三方依赖。

重要：stdout 只能输出 JSON-RPC 报文，所有日志走 stderr。
"""
import json
import os
import sys
import time
import traceback

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from ps_com import PSCom, PSError  # noqa: E402
import ps_dialogs  # noqa: E402

PROTOCOL_VERSION = "2024-11-05"
SERVER_NAME = "ps-suite-mcp"
SERVER_VERSION = "0.1.0"


def log(msg):
    try:
        sys.stderr.write("[ps-suite] %s\n" % msg)
        sys.stderr.flush()
    except Exception:  # noqa: BLE001
        pass


# ---------------------------------------------------------------- session
class Session(object):
    """保持一条到 Photoshop 的 COM 长连接，失败时自动重建。"""

    def __init__(self):
        self.ps = None

    def get(self):
        if self.ps is None:
            log("连接 Photoshop ...")
            self.ps = PSCom()
            self.ps.connect(wait_seconds=120)
            log("已连接，版本 %s" % self.ps.version)
        return self.ps

    def reset(self):
        self.ps = None

    def call(self, cmd, params=None):
        """调用 bridge 命令；遇到 PS 被模态框卡住时清理并重试一次。"""
        last = None
        for attempt in range(2):
            try:
                return self.get().call(cmd, params or {})
            except Exception as exc:  # noqa: BLE001
                last = exc
                text = str(exc)
                busy = ("正在使用中" in text) or ("CALL_REJECTED" in text) or ("-2147417846" in text)
                if attempt == 0:
                    if busy:
                        n, msgs = ps_dialogs.dismiss_safe()
                        log("检测到 PS 被模态框阻塞，已清理 %d 个：%s" % (n, msgs))
                        self.reset()
                    else:
                        self.reset()
                    time.sleep(1.0)
                    continue
                raise
        raise last if last else PSError("未知调用失败")


SESSION = Session()


# ---------------------------------------------------------------- helpers
def _need(args, *keys):
    missing = [k for k in keys if args.get(k) in (None, "")]
    if missing:
        raise ValueError("缺少必需参数：%s" % ", ".join(missing))


def _json(data):
    # bridge 返回的 {"ok": true, ...} 中的 ok 字段对使用者是冗余的，剥掉
    if isinstance(data, dict) and data.get("ok") is True:
        data = dict((k, v) for k, v in data.items() if k != "ok")
    return json.dumps(data, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------- tool impls
def t_status(args):
    ps = SESSION.get()
    docs = ps.list_documents()
    return _json({
        "connected": True,
        "photoshop_version": ps.version,
        "prog_id": "Photoshop.Application",
        "open_documents": docs,
    })


def t_list_documents(args):
    return _json(SESSION.get().list_documents())


def t_doc_info(args):
    return _json(SESSION.call("info"))


def t_activate_document(args):
    _need(args, "name")
    name = SESSION.get().activate_document(args["name"])
    return _json(SESSION.call("info"))


def t_layer_tree(args):
    return _json(SESSION.call("tree", {"max_depth": int(args.get("max_depth", 8))}))


def t_find_layer(args):
    _need(args, "key")
    return _json(SESSION.call("find", {"key": args["key"]}))


def t_smart_info(args):
    _need(args, "key")
    found = SESSION.call("find", {"key": args["key"]})
    lyr = found.get("layer", {})
    info = lyr.get("transform")
    if not info:
        return _json({"found": False, "reason": "该图层不是智能对象或无法读取 smartObjectMore",
                      "layer": lyr})
    return _json({"found": True, "path": lyr.get("path"), "name": lyr.get("name"),
                  "smart": info, "bounds": lyr.get("bounds")})


def t_mask_info(args):
    _need(args, "key")
    return _json(SESSION.call("mask_info", {"key": args["key"]}))


def t_unlink_mask(args):
    _need(args, "key")
    return _json(SESSION.call("unlink_mask", {"key": args["key"]}))


def t_set_text(args):
    _need(args, "key")
    params = {"key": args["key"]}
    for k in ("text", "font", "size_pt", "tracking", "color_hex",
              "justification", "faux_bold", "faux_italic"):
        if k in args and args[k] is not None:
            params[k] = args[k]
    return _json(SESSION.call("set_text", params))


def t_replace_smart(args):
    _need(args, "key", "image")
    return _json(SESSION.call("replace_smart", {"key": args["key"], "image": args["image"]}))


def t_place_image(args):
    _need(args, "image")
    params = {"image": args["image"]}
    if args.get("name"):
        params["name"] = args["name"]
    return _json(SESSION.call("place_image", params))


def t_fit_to_box(args):
    _need(args, "key")
    if not args.get("box") and not args.get("from_layer"):
        raise ValueError("必须提供 box（[x1,y1,x2,y2]）或 from_layer（窗口图层名）")
    params = {
        "key": args["key"],
        "mode": args.get("mode") or "cover",
        "align": args.get("align") or "center",
    }
    if args.get("box"):
        params["box"] = args["box"]
    if args.get("from_layer"):
        params["from_layer"] = args["from_layer"]
    for k in ("extra_scale", "offset_x", "offset_y"):
        if args.get(k) is not None:
            params[k] = args[k]
    return _json(SESSION.call("fit_to_box", params))


def t_transform(args):
    _need(args, "key")
    params = {"key": args["key"]}
    for k in ("percent", "percent_x", "percent_y", "dx", "dy"):
        if args.get(k) is not None:
            params[k] = args[k]
    params["anchor"] = args.get("anchor") or "center"
    return _json(SESSION.call("transform", params))


def t_set_visible(args):
    _need(args, "key")
    return _json(SESSION.call("set_visible", {"key": args["key"],
                                              "visible": bool(args.get("visible", True))}))


def t_select_layer(args):
    _need(args, "key")
    return _json(SESSION.call("select", {"key": args["key"]}))


def t_rename_layer(args):
    _need(args, "key", "name")
    return _json(SESSION.call("rename", {"key": args["key"], "name": args["name"]}))


def t_duplicate_layer(args):
    _need(args, "key")
    params = {"key": args["key"]}
    if args.get("name"):
        params["name"] = args["name"]
    return _json(SESSION.call("duplicate", params))


def t_export(args):
    _need(args, "out_path")
    return _json(SESSION.call("export", {
        "out_path": args["out_path"],
        "fmt": args.get("fmt") or "jpg",
        "quality": int(args.get("quality", 100)),
    }))


def t_export_batch(args):
    _need(args, "out_dir", "specs")
    specs = args["specs"]
    if not isinstance(specs, list) or not specs:
        raise ValueError("specs 必须是非空数组，如 [{\"suffix\":\"main\",\"width\":1200}]")
    params = {
        "out_dir": args["out_dir"],
        "specs": specs,
        "fmt": args.get("fmt") or "jpg",
        "quality": int(args.get("quality", 100)),
    }
    if args.get("name"):
        params["name"] = args["name"]
    return _json(SESSION.call("export_batch", params))


def t_save_psd(args):
    _need(args, "out_path")
    return _json(SESSION.call("save_as", {"out_path": args["out_path"]}))


def t_open(args):
    _need(args, "path")
    return _json(SESSION.call("open", {"path": args["path"]}))


def t_close(args):
    return _json(SESSION.call("close", {"save": bool(args.get("save", False))}))


def t_run_jsx(args):
    _need(args, "code")
    return _json(SESSION.call("run_jsx", {"code": args["code"]}))


# ---------------------------------------------------------------- tool schema
def _obj(props, required=None):
    schema = {"type": "object", "properties": props}
    if required:
        schema["required"] = required
    return schema


TOOLS = [
    {
        "name": "ps_status",
        "description": "检查 Photoshop 连接状态，返回 PS 版本与所有已打开文档。任何操作前先调用它确认通道可用。",
        "inputSchema": _obj({}),
        "handler": t_status,
    },
    {
        "name": "ps_list_documents",
        "description": "列出 Photoshop 中所有已打开的文档（索引、文件名、完整路径）。",
        "inputSchema": _obj({}),
        "handler": t_list_documents,
    },
    {
        "name": "ps_doc_info",
        "description": "读取当前活动文档的信息：画布尺寸、分辨率、色彩模式、文件路径、图层数。",
        "inputSchema": _obj({}),
        "handler": t_doc_info,
    },
    {
        "name": "ps_activate_document",
        "description": "把指定的已打开文档切换为活动文档（后续操作都作用于活动文档）。",
        "inputSchema": _obj({"name": {"type": "string", "description": "文档文件名，如 M05.psd"}}, ["name"]),
        "handler": t_activate_document,
    },
    {
        "name": "ps_layer_tree",
        "description": "读取当前文档的完整图层树。每个图层返回：路径、名称、类型、可见性、透明度、混合模式、像素边界；文字层附文字内容/字体/字号/字距/颜色；智能对象附原始尺寸、真实四角坐标、放置尺寸与缩放比。套版前必须先用它确认图层命名与结构。",
        "inputSchema": _obj({"max_depth": {"type": "integer", "description": "图层组递归深度，默认 8"}}),
        "handler": t_layer_tree,
    },
    {
        "name": "ps_find_layer",
        "description": "按图层名或完整路径查找单个图层并返回其完整属性。支持模糊匹配：忽略中英文括号差异、空格与大小写。",
        "inputSchema": _obj({"key": {"type": "string", "description": "图层名或路径，如 '主图_咖啡' 或 '05_主商品/主图_咖啡'"}}, ["key"]),
        "handler": t_find_layer,
    },
    {
        "name": "ps_smart_info",
        "description": "读取智能对象的真实放置信息：原始像素尺寸、内容框真实四角坐标、放置宽高、缩放比、是否等比。注意：真实四角不受图层蒙版影响，与 layer.bounds 不同——判断等比适配必须用本工具的数据。",
        "inputSchema": _obj({"key": {"type": "string", "description": "智能对象图层名或路径"}}, ["key"]),
        "handler": t_smart_info,
    },
    {
        "name": "ps_mask_info",
        "description": "读取图层蒙版信息：是否有图层蒙版/矢量蒙版、蒙版是否与图层联动、是否为剪贴蒙版、填充密度与羽化、所属图层组。用于确认「固定显示窗口」的结构。",
        "inputSchema": _obj({"key": {"type": "string"}}, ["key"]),
        "handler": t_mask_info,
    },
    {
        "name": "ps_unlink_mask",
        "description": "解除图层与其蒙版之间的联动。套版缩放图片前必须执行，否则会把固定显示窗口的蒙版一起缩放，导致窗口变形。",
        "inputSchema": _obj({"key": {"type": "string"}}, ["key"]),
        "handler": t_unlink_mask,
    },
    {
        "name": "ps_set_text",
        "description": "修改文字图层的属性：文案内容、字体、字号(Pt)、字距、颜色(HEX)、对齐方式、仿粗体/斜体。返回修改前后的实际值，便于核对排版适配效果。",
        "inputSchema": _obj({
            "key": {"type": "string", "description": "文字图层名或路径"},
            "text": {"type": "string", "description": "新的文案内容"},
            "font": {"type": "string", "description": "字体 PostScript 名，如 MicrosoftYaHei-Bold"},
            "size_pt": {"type": "number", "description": "字号，单位 Pt"},
            "tracking": {"type": "number", "description": "字距"},
            "color_hex": {"type": "string", "description": "颜色，如 FF0000"},
            "justification": {"type": "string", "description": "对齐：left/center/right/justify"},
            "faux_bold": {"type": "boolean"},
            "faux_italic": {"type": "boolean"},
        }, ["key"]),
        "handler": t_set_text,
    },
    {
        "name": "ps_replace_smart",
        "description": "替换智能对象的内容为指定图片文件（保留原图层位置、变换与蒙版）。这是套版替换商品图/背景图/绒毛窗口图的核心动作。返回替换前后的真实四角数据。",
        "inputSchema": _obj({
            "key": {"type": "string", "description": "智能对象图层名或路径"},
            "image": {"type": "string", "description": "新图片的绝对路径（正斜杠或反斜杠都可）"},
        }, ["key", "image"]),
        "handler": t_replace_smart,
    },
    {
        "name": "ps_place_image",
        "description": "把图片文件置入当前文档，成为一个新的智能对象图层。用于新增辅助图/细节图，或在无模板时新建图片层。",
        "inputSchema": _obj({
            "image": {"type": "string", "description": "图片绝对路径"},
            "name": {"type": "string", "description": "新图层名称"},
        }, ["image"]),
        "handler": t_place_image,
    },
    {
        "name": "ps_fit_to_box",
        "description": "把智能对象按目标框等比适配（套版定位核心）。按真实四角计算缩放，再精确平移到目标框内。mode=cover 铺满（默认，长方形配色小图用），contain 完整放入。align 控制对齐：center/top/bottom/left/right/top_left 等。绝不改变框外的任何内容。",
        "inputSchema": _obj({
            "key": {"type": "string", "description": "要适配的智能对象图层"},
            "box": {"type": "array", "items": {"type": "number"},
                    "description": "目标框 [x1,y1,x2,y2]（文档像素坐标）"},
            "from_layer": {"type": "string", "description": "改为从某个窗口图层的边界取目标框（比 box 更贴合模板）"},
            "mode": {"type": "string", "enum": ["cover", "contain"], "description": "cover 铺满 / contain 完整放入，默认 cover"},
            "align": {"type": "string", "description": "对齐方式，默认 center"},
            "extra_scale": {"type": "number", "description": "在适配比例上再乘的系数，用于刻意放大或缩小"},
            "offset_x": {"type": "number", "description": "对齐后额外水平位移（px），用于把主体移到合适位置"},
            "offset_y": {"type": "number", "description": "对齐后额外垂直位移（px）"},
        }, ["key"]),
        "handler": t_fit_to_box,
    },
    {
        "name": "ps_transform",
        "description": "对图层做相对缩放与位移。percent 同时作用于宽高；也可用 percent_x/percent_y 单独控制（非等比）。anchor 指定缩放锚点：center（默认）/top_left/top_right/bottom_left/bottom_right。dx/dy 为像素位移。",
        "inputSchema": _obj({
            "key": {"type": "string"},
            "percent": {"type": "number", "description": "宽高同时缩放的百分比，100 表示不变"},
            "percent_x": {"type": "number", "description": "单独的水平缩放百分比"},
            "percent_y": {"type": "number", "description": "单独的垂直缩放百分比"},
            "dx": {"type": "number", "description": "水平位移 px"},
            "dy": {"type": "number", "description": "垂直位移 px"},
            "anchor": {"type": "string", "description": "缩放锚点，默认 center"},
        }, ["key"]),
        "handler": t_transform,
    },
    {
        "name": "ps_set_visible",
        "description": "显示或隐藏指定图层。用于控制火焰、固定标签、「常规/加绒可选」等图层的开关。",
        "inputSchema": _obj({
            "key": {"type": "string"},
            "visible": {"type": "boolean", "description": "true 显示，false 隐藏"},
        }, ["key", "visible"]),
        "handler": t_set_visible,
    },
    {
        "name": "ps_select_layer",
        "description": "选中指定图层（使其成为当前图层）。",
        "inputSchema": _obj({"key": {"type": "string"}}, ["key"]),
        "handler": t_select_layer,
    },
    {
        "name": "ps_rename_layer",
        "description": "重命名图层。",
        "inputSchema": _obj({"key": {"type": "string"}, "name": {"type": "string"}}, ["key", "name"]),
        "handler": t_rename_layer,
    },
    {
        "name": "ps_duplicate_layer",
        "description": "复制图层，可同时指定新图层名。",
        "inputSchema": _obj({"key": {"type": "string"}, "name": {"type": "string"}}, ["key"]),
        "handler": t_duplicate_layer,
    },
    {
        "name": "ps_export",
        "description": "把当前文档导出为 JPG 或 PNG（实际像素尺寸）。",
        "inputSchema": _obj({
            "out_path": {"type": "string", "description": "输出文件绝对路径"},
            "fmt": {"type": "string", "enum": ["jpg", "png"], "description": "默认 jpg"},
            "quality": {"type": "integer", "description": "JPG 质量 0-100，默认 100"},
        }, ["out_path"]),
        "handler": t_export,
    },
    {
        "name": "ps_export_batch",
        "description": "批量导出多个规格。逐个复制文档副本并缩放到目标宽度后导出，原文档完全不受影响。specs 为数组，每项形如 {\"suffix\":\"main\",\"width\":1200,\"fmt\":\"jpg\",\"quality\":100}；只给 width 时高度自动等比。",
        "inputSchema": _obj({
            "out_dir": {"type": "string", "description": "输出目录（不存在会自动创建）"},
            "specs": {"type": "array", "items": {"type": "object"},
                      "description": "规格数组，如 [{\"suffix\":\"主图\",\"width\":1200},{\"suffix\":\"详情\",\"width\":800}]"},
            "name": {"type": "string", "description": "输出文件名前缀，默认取文档名"},
            "fmt": {"type": "string", "enum": ["jpg", "png"]},
            "quality": {"type": "integer"},
        }, ["out_dir", "specs"]),
        "handler": t_export_batch,
    },
    {
        "name": "ps_save_psd",
        "description": "把当前文档另存为分层可编辑的 PSD 文件。",
        "inputSchema": _obj({"out_path": {"type": "string"}}, ["out_path"]),
        "handler": t_save_psd,
    },
    {
        "name": "ps_open",
        "description": "在 Photoshop 中打开一个文件（PSD 或图片），并返回其尺寸信息。",
        "inputSchema": _obj({"path": {"type": "string", "description": "文件绝对路径"}}, ["path"]),
        "handler": t_open,
    },
    {
        "name": "ps_close",
        "description": "关闭当前活动文档。默认不保存更改。",
        "inputSchema": _obj({"save": {"type": "boolean", "description": "是否保存更改，默认 false"}}),
        "handler": t_close,
    },
    {
        "name": "ps_run_jsx",
        "description": "逃生舱：直接执行一段 ExtendScript 代码并返回结果。当现有工具无法覆盖某个特殊操作时使用。",
        "inputSchema": _obj({"code": {"type": "string", "description": "ExtendScript 源码"}}, ["code"]),
        "handler": t_run_jsx,
    },
]

TOOL_MAP = {t["name"]: t for t in TOOLS}


# ---------------------------------------------------------------- rpc
def make_result(mid, result):
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def make_error(mid, code, message, data=None):
    err = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": mid, "error": err}


def handle(msg):
    method = msg.get("method")
    mid = msg.get("id")
    params = msg.get("params") or {}

    # 通知类消息（无 id）不回复
    if mid is None and method and method.startswith("notifications/"):
        return None

    if method == "initialize":
        client_pv = params.get("protocolVersion") or PROTOCOL_VERSION
        return make_result(mid, {
            "protocolVersion": client_pv,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
        })

    if method == "ping":
        return make_result(mid, {})

    if method == "tools/list":
        return make_result(mid, {
            "tools": [{"name": t["name"], "description": t["description"],
                       "inputSchema": t["inputSchema"]} for t in TOOLS]
        })

    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        tool = TOOL_MAP.get(name)
        if not tool:
            return make_result(mid, {
                "content": [{"type": "text", "text": "未知工具：%s" % name}],
                "isError": True,
            })
        try:
            text = tool["handler"](args)
            return make_result(mid, {
                "content": [{"type": "text", "text": text}],
                "isError": False,
            })
        except Exception as exc:  # noqa: BLE001
            log("工具 %s 失败：%s\n%s" % (name, exc, traceback.format_exc()))
            return make_result(mid, {
                "content": [{"type": "text", "text": "执行失败：%s" % exc}],
                "isError": True,
            })

    if mid is None:
        return None
    return make_error(mid, -32601, "未实现的方法：%s" % method)


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    log("%s v%s 启动" % (SERVER_NAME, SERVER_VERSION))
    for raw in sys.stdin:
        line = raw.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            log("无法解析的报文：%s" % line[:200])
            continue
        try:
            resp = handle(msg)
        except Exception as exc:  # noqa: BLE001
            log("处理报文异常：%s\n%s" % (exc, traceback.format_exc()))
            if msg.get("id") is not None:
                resp = make_error(msg.get("id"), -32603, "内部错误：%s" % exc)
            else:
                resp = None
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
