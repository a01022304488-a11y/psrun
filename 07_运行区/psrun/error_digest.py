# -*- coding: utf-8 -*-
"""error_digest.py —— 把验收/契约的代码翻译成「人话 + 动作」。

为什么要这个：
  `check_suite` 输出 `❌ E165 文字不压主体 视频图2 间隙-326px(<8)`，
  操作员看不懂「-326px」该改哪；`E161 位移夹取` 也不知道要不要处理。
  这里把每个码映射成一句人话 + 一组合法动作，页面直接渲染成按钮。

设计约束：
  · 纯数据（ERRORS 字典），代码里不写 `if code == 'E165'` 分支；
  · 未登记的码，`explain()` 原样返回，不吞掉；
  · 动作 op 只是**标记**，真正执行由调用方（api/web）决定，
    避免这个模块反向依赖 suite / check_suite。
"""

ERRORS = {
    # ---- 输入/口径（preflight / suite）----
    "SITTING_NEEDS_BLANK": {
        "title": "坐姿素材只能套空白模板",
        "why": ("主图1 素材是坐姿/近景（人物框宽高比 ≥ 阈值），人物横向占满画幅，"
                "M01 这类「人物在一侧 + 文案在另一侧」的版式放不下右侧文案区。"),
        "fix": ("系统已自动改用空白模板 M69（只换底图、居中，不排标题文案）；"
                "要套其它模板，请换站立全身、右侧留白的素材。"),
        "actions": [{"op": "open_detail", "label": "看成品"},
                    {"op": "none", "label": "了解"}],
    },
    # ---- 验收项（check_suite）----
    "E165": {
        "title": "文字压住人物",
        "why": "文案区左缘没有退到人物（含手臂/背包）右缘之外，成品上字会压在人身上。",
        "fix": "位移没让够，或这张素材太宽。",
        "actions": [{"op": "replan", "label": "重算位移"},
                    {"op": "open_detail", "label": "看这张图"}],
    },
    "E168": {
        "title": "框与小图错位",
        "why": "排版收窄时只缩了装饰框，没缩同一张卡片里的小图窗口，小图会出血到框外。",
        "fix": "重算位移/收窄；若重复出现，说明该母版有两层结构要登记进收窄列表。",
        "actions": [{"op": "replan", "label": "重算位移"},
                    {"op": "open_detail", "label": "看这张图"}],
    },
    "E15.2": {
        "title": "卡片压住人物",
        "why": "视频图3 的人物右缘离右侧卡片太近，间隙小于 15px。",
        "fix": "位移不够，或素材构图偏右。",
        "actions": [{"op": "replan", "label": "重算位移"}],
    },
    "E161": {
        "title": "位移触到安全边",
        "why": "为了避开文案把人物左移，但再移就会裁到人物（左缘不足安全边），系统已自动夹住。",
        "fix": "通常无需处理；若成品仍压字，说明素材本身太宽，需要换素材。",
        "actions": [{"op": "none", "label": "了解"}],
    },
    "E1": {
        "title": "标题两行不齐",
        "why": "主标题两行的左右缘差值超过容差。母版本身错落排布时属正常。",
        "fix": "先看母版是否本就错落；不是的话查文字槽位字数。",
        "actions": [{"op": "open_detail", "label": "看成品"}],
    },
    "E7": {
        "title": "成品缺失或尺寸不对",
        "why": "该出的图没出，或边长与飞书「输出尺寸」不符。",
        "fix": "多为某一步失败导致文件没落地。",
        "actions": [{"op": "rerun", "label": "重出这张"}],
    },
    "E2": {
        "title": "视频图2/3 疑似复用主图大图",
        "why": "整图相似度太高，可能模板槽位没替换成功。",
        "fix": "检查该步的素材槽是否填对。",
        "actions": [{"op": "open_detail", "label": "看成品"}],
    },
    "E96": {
        "title": "模板改过，几何缓存过期",
        "why": "母版 PSD 比 specs 里的几何缓存新，文字槽位/火焰组/位移都可能已变。",
        "fix": "必须重抽 spec，否则一切几何判断都按旧母版算。",
        "actions": [{"op": "regen_spec", "label": "重抽这些 spec"}],
    },
    # ---- 输入契约（input_contract）----
    "NOT_IN_ENUM": {
        "title": "填了不存在的选项",
        "why": "这一格的值不在飞书下拉/母版库允许的范围内。",
        "fix": "改成合法值。",
        "actions": [{"op": "show_options", "label": "看合法值"}],
    },
    "MARKDOWN_LINK": {
        "title": "路径被转成了链接",
        "why": "飞书把 `3.PS` 这类片段自动识别成域名并转成超链接，API 返回带 Markdown。",
        "fix": "引擎已能自动还原，无需处理；只有还原后仍不是路径才需要改。",
        "actions": [{"op": "none", "label": "了解"}],
    },
    "MD_LINK_AUTOFIX": {
        "title": "路径已自动还原",
        "why": "飞书把 `3.PS` 转成了链接，引擎已还原成纯路径。",
        "fix": "无需处理。",
        "actions": [{"op": "none", "label": "了解"}],
    },
    "SUSPECT_INSTRUCTION": {
        "title": "文案写成了说明句",
        "why": "这一格是「文案跟模板一样，都是：X」这类口径说明，不是标题本身。",
        "fix": "只填标题文字。",
        "actions": [{"op": "none", "label": "了解"}],
    },
    "SENTENCE_PUNCT": {
        "title": "标题含句读标点",
        "why": "标题里出现「，。；」通常是整句被塞进来了，会按槽位截断成乱码。",
        "fix": "只保留短标题。",
        "actions": [{"op": "none", "label": "了解"}],
    },
    "COPY_TOO_LONG": {
        "title": "文案过长",
        "why": "超过槽位能容纳的字数，会被 E122 截断。",
        "fix": "压到规定字数内。",
        "actions": [{"op": "none", "label": "了解"}],
    },
    "COLOR_SEQ_SUFFIX": {
        "title": "颜色名带序号",
        "why": "`黑色 (3)` 这类序号会被印到成品上。",
        "fix": "去掉括号和数字。",
        "actions": [{"op": "none", "label": "了解"}],
    },
    "DUP_BASE_COLOR": {
        "title": "同一基色重复",
        "why": "会导致视频图4 选错格数。",
        "fix": "常规色与「X加绒」并存是合法的，但同一个基色不要重复写两次。",
        "actions": [{"op": "none", "label": "了解"}],
    },
    "READONLY_FIELD": {
        "title": "填了只读字段",
        "why": "「成品位置」是程序回写的结果，不作为输入。",
        "fix": "留空。",
        "actions": [{"op": "none", "label": "了解"}],
    },
    "MISSING_FIELD": {
        "title": "必填项为空",
        "why": "少了这条没法出图。",
        "fix": "补上。",
        "actions": [{"op": "none", "label": "了解"}],
    },
    "QUOTED_PATH": {
        "title": "路径带引号",
        "why": "首尾引号会被当成路径的一部分。",
        "fix": "去掉引号。",
        "actions": [{"op": "none", "label": "了解"}],
    },
    "MULTILINE_PATH": {
        "title": "路径里有换行",
        "why": "路径必须是单行。",
        "fix": "删掉换行。",
        "actions": [{"op": "none", "label": "了解"}],
    },
}


def explain(code, fallback=""):
    """返回 {'code','title','why','fix','actions'}；未登记则 title 用原码。"""
    d = ERRORS.get(str(code))
    if not d:
        return {"code": code, "title": str(code), "why": fallback or "",
                "fix": "", "actions": []}
    return {"code": code, "title": d["title"], "why": d["why"],
            "fix": d["fix"], "actions": list(d.get("actions") or [])}


if __name__ == "__main__":
    import sys
    for c in (sys.argv[1:] or sorted(ERRORS)):
        e = explain(c)
        print("%-20s %s" % (e["code"], e["title"]))
        print("   为什么：%s" % e["why"])
        print("   怎么办：%s" % e["fix"])
        if e["actions"]:
            print("   动作：%s" % " / ".join(a["label"] for a in e["actions"]))
