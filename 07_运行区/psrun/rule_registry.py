# -*- coding: utf-8 -*-
"""E 系列规则落地登记表（2026-11-26）。

## 为什么要有这张表

网页端「规则库」的档位是算出来的：`api/server.py::rules_doc()` 扫
「`psrun/*.py` 里有没有这个编号」+「`check_suite.py` 里有没有同名验收」，
两边都没有就显示 **仅文档**。

问题是有一批规则**天生无法自动判定** —— 目检口径、构图审美、一次性事故记录、
参数备忘。它们永远落不进那两个判据里，于是一直挂在「仅文档」，看起来像没人管。
这张表给每条一个**明确归属**，四种 mode：

| mode | 含义 | 页面显示 |
|---|---|---|
| `auto` | 有独立自动验收（或并入某个已有验收项，见 merged_into） | 闭环 / 并入 Exxx |
| `code` | 代码里已实现，只是没有独立验收（工序类规则本该如此） | 只有代码 |
| `manual` | **只能人工确认**：登记「看什么、怎么判」，验收时列出来，不假装自动 | 人工确认 |
| `dead` | 作废 / 一次性记录，不再作为规则执行 | 已作废 |

**纪律**：`manual` 不是「未落地」。它有明确检查动作与判据，只是执行者是人。
往 `auto` 里塞恒绿的空检查、或把人工项冒充自动通过，都算造假绿（见 E165/E220 的教训）。

## 维护

- 新增 E 条目 → 在这里加一行；`mode=auto` 必须能在 `check_suite.py` 找到同名验收。
- `impl` 写「文件:函数/常量」，没有实现写 `-`，并在 `note` 里说明缺口。
- 每条改完跑 `python 06_工具/build_rule_index.py` 重建索引。
"""

# mode: auto / code / manual / dead
# auto 的 merged_into：这条规则的验收已并入另一个 E 编号，避免重复造闸
RULES = {
    # ---------------- 早期基础规则 ----------------
    "E4": {
        "mode": "manual", "impl": "psrun/organize.py: iou()/pants_mask()",
        "note": "SKU 与主图1 同角度同取景：并排目检，裤腿剪影高度占比差 ≤3%、水平位置差 ≤20px。"
                "自动判定需要剪影提取，误判率高，暂不自动化。"},
    "E5": {
        "mode": "dead", "impl": "-",
        "note": "2026-10-22 起被 E55「素材优先」取代，不再执行。"},
    "E11": {
        "mode": "code", "impl": "psrun/suite.py: make_pipeline_steps() / stage_of()；"
                                "psrun/minimal.py: TPL{}（每类模板独立动作表）",
        "note": "按模板查表跑最小工序：每个模板走自己的 TPL 分支，没有万能流水线。"},
    "E16": {
        "mode": "code", "impl": "psrun/suite.py: stage_group() / exec_staged()（--stage 1/2/3）",
        "note": "分批产出：基础图 → 套版图 → 比例衍生，准备动作分摊到各批，不集中前置。"},
    "E24": {
        "mode": "auto", "merged_into": "E25", "impl": "psrun/suite.py: V2_SHIFT_BY / 实位算法",
        "note": "视频图2 人物位移按母版给：已并入 E25「按人物实位算」，不再用固定常量。"},
    "E30": {
        "mode": "code", "impl": "psrun/minimal.py: TPL['sku']['photos'][0]['box']、TPL['sku_fleece']",
        "note": "SKU 模板照片框位置：box 与母版窗口同步（常规 [0,-105,800,695] / 加绒 [0,-107,800,693]）。"},
    "E34": {
        "mode": "code", "impl": "psrun/suite.py: _eng_for() 的 sentence_case 分支",
        "note": "英文大小写跟随母版：母版全大写就全大写，母版句首大写就句首大写。"},

    # ---------------- 人物 / 量测 ----------------
    "E53": {
        "mode": "manual", "impl": "psrun/ps_bbox.py: warm()/measure()/autoCutout；"
                                 "主路径已改 pants_edges",
        "note": "人物实位识别：现用裤色量测（E214/E218），PS「选择主体」只用于坐姿判定兜底。"
                "每次换新场景素材时目检一次人物框是否贴合。"},
    "E56": {
        "mode": "code", "impl": "psrun/suite.py: extra_layer_names() / title_row_split()",
        "note": "M11/M15/M17/M18 的文案键与标题结构：按层名表绑定，不靠字数猜。"},
    "E63": {
        "mode": "code", "impl": "psrun/suite.py: V3_CARD_LEFT / V3_SRC_FIX / V3_PAD_FIX；"
                                "check_suite.py: CARD_GEOM / GAP_E152",
        "note": "视频图3 卡片间隙：按卡片纵向范围量，不把卡片边框/地面当人物。"},
    "E65": {
        "mode": "code", "impl": "psrun/suite.py: has_aux_slots()（只认智能对象且必须有 soCanvas）",
        "note": "小图槽位只认智能对象，空组名不算槽位。"},
    "E66": {
        "mode": "auto", "merged_into": "E69", "impl": "psrun/suite.py: extra_layer_names()",
        "note": "M04 棉花材质卡：SO 替换 + 文案按母版给；「第2/3张」口径已被 E69 取代。"},
    "E68": {
        "mode": "manual", "impl": "-",
        "note": "minimal 步骤偶发「没刷新成品」：看工序表里该步耗时 <0.5s 且成品 mtime 没变时，"
                "用 `--only <文件名>` 单张复跑一次。`_fresh()` 已能判 mtime，但无法自动复跑。"},

    # ---------------- 母版族 / 文案绑定 ----------------
    "E72": {
        "mode": "manual", "impl": "artifacts: place_flame.py（只算坐标框，复制/缩放脚本不在库）",
        "note": "M12 类无火焰母版补火焰组：换这类母版时人工确认组已贴到腰侧、不压主体。"},
    "E73": {
        "mode": "code", "impl": "psrun/suite.py: bind_new_master() / v2_bounds_left() / title_centers_close()",
        "note": "M19–M68 文案绑定：按层名 + 字号 + 语言分流，小图缺失时 v2_bounds_left 返回 None。"},
    "E74": {
        "mode": "code", "impl": "psrun/suite.py: TITLE_SPLIT / title_split_for() + 「/」单行分支",
        "note": "母版 A/B 单行副标不许拆两行；标题分行按语义钉死（2688 → 肌理/细腻感）。"},
    "E75": {
        "mode": "code", "impl": "psrun/suite.py: colors 空兜底 / new_master_titles() / "
                                "title_pill_centered() / _eng_for(used, allow_fleece)",
        "note": "M38/M50 四个坑：颜色列空、标题层名、底衬伸缩、英文行数，均已按母版处理。"},
    "E76": {
        "mode": "dead", "impl": "-",
        "note": "「同一款 × 全部母版各出一张」是 2026-10-26 的一次性对比任务（2689/M01–M68），"
                "不是常驻规则。"},
    "E77": {
        "mode": "code", "impl": "psrun/suite.py: multiply_layers() / exact_cjk() / _eng_exact()；"
                                "psrun/pipeline.py: jsx_set_blend() / center_one()",
        "note": "批量套版两类系统性问题：正片叠底清单按母版算，不跨母版复用；文字按精确串写。"},

    # ---------------- 实测记录 / 参数备忘 ----------------
    "E90": {
        "mode": "dead", "impl": "-",
        "note": "需求 88–92（209/320/328/329/2035）的一批实测记录，可执行部分已拆进 E73/E75/E15.2，"
                "本条只作历史参考，不再当规则执行。"},
    "E101": {
        "mode": "auto", "merged_into": "E208", "impl": "psrun/pipeline.py: hero_original()；"
                                                       "check_suite.py: e208_hero_original_shift()",
        "note": "--plan 打印位移 vs 实际出图：已由 E208 直接核成品 PSD 的 01T 左缘，比对比日志可靠。"},
    "E119": {
        "mode": "auto", "merged_into": "E206", "impl": "psrun/suite.py: _measure_stage() 每次重算；"
                                                       "check_suite.py: E206/E216",
        "note": "视频图3 位移算出 0 = 量测缓存缺失：E206「每次重算 + 留痕」已从根上消除该问题；"
                "单张重出也走同一路径。"},
    "E125": {
        "mode": "code", "impl": "psrun/suite.py: LAYER_TEXT_FIX（键取层名末段）",
        "note": "母版层名被截断时，FIX 表的键必须用截断后的名字（M28 实测）。"},
    "E172": {
        "mode": "code", "impl": "psrun/suite.py: LAYER_TEXT_FIX[('M73','英文第二行（可编辑）')]",
        "note": "英文右对齐 + 固定框宽：超框会被整段裁掉。M73 的串仍按母版长度给，"
                "换 M73 批次时目检一次右缘不越框。"},

    # ---------------- 比例键 / SKU 摆法 ----------------
    "E174": {
        "mode": "code", "impl": "psrun/suite.py: eng_fill(rname) 按比例母版各自绑定",
        "note": "M73 类母版 LAYER_TEXT_FIX 的比例键：三个比例各绑各的，不共用 1比1 的键。"},
    "E175": {
        "mode": "code", "impl": "psrun/suite.py: flat_sku_box() / SKU_BASE_BOX",
        "note": "白底平铺 SKU：上面齐图片上边、下面齐红色组件上边。"},
    "E176": {
        "mode": "manual", "impl": "-（返修脚本不在库）",
        "note": "SKU 换色返修：以已定稿成品 PSD 为模板重套，只换底图 + 色名，别整套重跑。"},
    "E176.1": {
        "mode": "manual", "impl": "psrun/minimal.py: TPL['sku'] / TPL['sku_fleece'] 各自写死 box",
        "note": "加绒版只有一层照片、常规版两层：换色返修后目检六张裤子 bbox 是否一致（缺口：未做自动比对）。"},
    "E180": {
        "mode": "manual", "impl": "psrun/cutout_rembg.py（去色污染反解前景色）",
        "note": "透明图抠完还有白边：看 alpha 半透明像素 <50%、偏白像素 <5%；"
                "不达标按 E180 四步清理（收紧 alpha / 连通白区 / 剥外缘 / 复检）。"},
    "E182": {
        "mode": "manual", "impl": "psrun/input_contract.py: instruction_markers（判为非法输入）",
        "note": "飞书写「跟模板一样，都是：X」→ 文字层必须保留母版原文。契约会拦，"
                "但改单后要目检一次文字没被替换成这句话。"},

    # ---------------- M69 / 空模板 ----------------
    "E183": {
        "mode": "manual", "impl": "psrun/suite.py: SKU_FLAT_TOP=6（未按本条归零）",
        "note": "白底平铺 SKU 内容顶要 y=0。当前全局顶边仍是 6px，属已知缺口；"
                "出这类 SKU 时目检内容顶是否贴图片上边，偏差 >6px 记问题。"},
    "E186": {
        "mode": "code", "impl": "psrun/suite.py: bind_color_cards() / template_slots() / layout_center_flame()",
        "note": "M71：标题两行 + 副标题「厚款供选」+ 三色卡；色卡左延与字号按母版。"},
    "E187": {
        "mode": "code", "impl": "psrun/minimal.py: wrapToWidth() 空格断点回退",
        "note": "吊牌段间只有空格时，用最近空格断行，成分名不被劈开（2026-11-26 落库）。"},

    # ---------------- 母版专用 / 特例 ----------------
    "E189": {
        "mode": "manual", "impl": "-（全库无 M77 分支）",
        "note": "仅 M77：组19 跟随绒裤、绒裤不出画、整体居中、4字/5字文案组互斥。"
                "接 M77 单时逐条对照母版目检，未做成自动判据。"},
    "E191": {
        "mode": "manual", "impl": "psrun/suite.py: TITLE_SPLIT 只有 2688",
        "note": "TUT/170 的 M39 要「上3下3、整词不截」，当前靠人工在 slot_copy 里拆好；"
                "没配就会走默认切分，接这单时先看标题两行是否成词。"},
    "E192": {
        "mode": "auto", "merged_into": "E217", "impl": "psrun/pipeline.py: is_center_only() / "
                                                       "replace_center_bottom()",
        "note": "M69 被放大 1.5 倍：E217 已改成「只替换层 2 + cover 居中」，不再 composite × K。"},
    "E194": {
        "mode": "auto", "merged_into": "E217", "impl": "psrun/pipeline.py: replace_center_bottom()",
        "note": "M69 火焰被拉伸：现在只切 visible，几何不动；由 E217 一并验收。"},
    "E195": {
        "mode": "auto", "merged_into": "E165", "impl": "check_suite.py: e165_text_zone()",
        "note": "深色裤位移=0 导致压字：E165 用独立几何重算文字带间隙，不再依赖位移值自证。"},
    "E196": {
        "mode": "dead", "impl": "config/psrun.json: safe_edge_by_label（80/50/20/50/50）",
        "note": "**2026-11-27 厅长裁定：以 E169.5 的 80/50/20 为准，本条 5px 口径作废。**"
                "代码一直按 E169.5 执行，E196 的 SAFE_EDGE_PX=5 从未启用；"
                "遇到「裤子宽 > 组件可用距离」的二选一，按 E169.5 安全边 + E169 的 40px 间距处理，"
                "冲突时人工在修复工单里给位移。"},
    "E196.1": {
        "mode": "dead", "impl": "-",
        "note": "E196 的适用条件，随 E196 一并作废（5px 方案没了，前提不用再判）。"},
    "E196.2": {
        "mode": "manual", "impl": "-（无 src_extend / FILL_FIX_BY_STYLE）",
        "note": "右移裁人后补背景：要用被裁掉的真实像素 + 40px 羽化。当前未实现，"
                "遇到 A/B 右移裁人时人工补背景。"},
    "E198": {
        "mode": "auto", "merged_into": "E170", "impl": "psrun/suite.py: _base_master_name() + "
                                                       "make_pipeline_steps()；check_suite: e170",
        "note": "「主图1」= 主图1 + 视频图1 + 长图：同一母版族一次生成三比例，E170 查跟随关系。"},
    "E200": {
        "mode": "dead", "impl": "-",
        "note": "需求170（观朗/25911）的一次性实测参数，供同类参考，不是规则。"},

    # ---------------- 量测 / A-B 实例记录 ----------------
    "E201.1": {
        "mode": "manual", "impl": "-",
        "note": "两个「修复悄悄不生效」的坑：改完位移后必须回读成品 PSD 的 01T 左缘（E208），"
                "不能只看日志说改了。"},
    "E201.2": {
        "mode": "code", "impl": "psrun/pants_edges.py: measure()（裤色主色相 + 肤色排除）",
        "note": "掩码按布料颜色选，避免量到上衣。"},
    "E201.4": {
        "mode": "manual", "impl": "-（无两点斜率反算）",
        "note": "衍生图位移系数 K 不是常数，要用相邻两点斜率反算；当前按画布比例固定换算，"
                "换非常规比例母版时人工核一次。"},
    "E201.5": {
        "mode": "code", "impl": "psrun/suite.py: v2_bounds_left()（文字层 min x + 小图 min x）",
        "note": "组件左缘取全组最左，A=B 可能需要右移。"},
    "E201.8": {
        "mode": "manual", "impl": "ps-bridge/src/ps_com.py（统一斜杠 + displayDialogs）",
        "note": "厅长手改 PSD 后的导出与补边：属于手工工序，改完目检补边羽化 40px。"},
    "E201.9": {
        "mode": "code", "impl": "psrun/suite.py: _v2_fit_raw() contain 分支 + _edge_ratio > 0.92",
        "note": "「主体左缘固定 30px」：先判定位模式，contain 的图做不到，日志会说明。"},
    "E201.10": {
        "mode": "code", "impl": "psrun/pants_edges.py: measure()（肤色排除 / 底部连续 / 最大簇）",
        "note": "量裤缘三条排除：阴影 / 暖色木门 / 衣服，由裤色锚 + 最低点锚实现。"},
    "E201.11": {
        "mode": "dead", "impl": "-",
        "note": "「主体距左 30px」四张实测记录（三张达成、一张卡 159），一次性案例。"},
    "E201.12": {
        "mode": "code", "impl": "psrun/suite.py: ab_center_meta()（allow_right 分支）",
        "note": "A=B 收口可能右移；照片右边界不足时补背景（补背景本身仍未实现，见 E196.2）。"},
    "E201.13": {
        "mode": "code", "impl": "check_suite.py: E15.2 的 90 分位 + E124 平滑复核",
        "note": "深色背景（黑棚）不再误报「卡片间隙 4px」。"},
    "E201.14": {
        "mode": "manual", "impl": "-",
        "note": "位移后人物变大/头顶贴边 ≠ re-fit：先看素材原图有没有拍到头顶，再判是否 re-fit。"},
    "E201.15": {
        "mode": "code", "impl": "psrun/suite.py: ab_center_meta()（组件在左 → 镜像 A/B）",
        "note": "M63 类母版 K 会偏，组件在左时用镜像 A/B。"},
    "E201.16": {
        "mode": "code", "impl": "check_suite.py: master_center_delta()（E1 例外）",
        "note": "位移有取景跳变；组件在左必须右移。"},
    "E201.17": {
        "mode": "manual", "impl": "-（无缩放墙判据）",
        "note": "位移撞「缩放墙」是取景切换不是平移上限：看到人物突然变大时人工判一次，"
                "别继续加位移。"},
    "E201.18": {
        "mode": "code", "impl": "check_suite.py: CARD_GEOM（按 y 范围）+ master_left_delta()",
        "note": "视频图3 的 A/B 按卡片纵向范围量；主图1 的 shift 斜率 1.5 已写进换算。"},
    "E201.19": {
        "mode": "manual", "impl": "psrun/suite.py: dedup_copy()（仍在 style 之后跑）",
        "note": "STYLE_COPY 会被 dedup_copy 二次覆盖：M62 这类有自定义标题的款，"
                "出图后目检标题没被去重改掉。"},

    # ---------------- 套版纪律 / 标题 ----------------
    "E202": {
        "mode": "manual", "impl": "psrun/pipeline.py: jsx_set_visible(...) 多处调用",
        "note": "组件只能替换不能关闭：出图后目检版式组件（黄条/色卡/相框）都在，"
                "只允许关火焰组外的装饰层。"},
    "E205": {
        "mode": "code", "impl": "psrun/suite.py: bind_new_master() 的单标题层分支（cap ≥ 3 保整串）",
        "note": "单槽 ≥3 字、只多 1–2 字时缩号保留整串，不截断。"},

    # ---------------- 套装（上衣 + 裤子两件）----------------
    "E273": {
        "mode": "code",
        "impl": "psrun/suit_layout.py: layout_boxes() / build()；api/server.py: /api/suit/*",
        "note": "套装双件 6:4 布局：上衣占可用宽 60%、裤子占 40%，中间留固定间隙互不遮挡；"
                "高度按各自素材宽高比 contain（不裁切不拉伸），垂直各自在服装区居中。"
                "可用宽 = 画布 − 左右边距 − 间隙，边距/间隙/垂直中心**从模板量**，见 TEMPLATES 表。"
                "裤子宽度优先（按高度 contain 会把宽度撑破 4 成）。"
                "落地：侧栏「套装套版」页 + /api/suit/{upload,file,templates,build}。"},
    "E274": {
        "mode": "code",
        "impl": "api/db.py: suit_requirements 表 / create_suit() / list_suits()；"
                "api/server.py: /api/suit-requirements；web-ui: SuitRequirements.tsx + SuitNew.tsx",
        "note": "套装需求清单：一行 = 一套（上衣 + 裤子）。"
                "**单独选**两列：档口/款号/品名/颜色/全色加绒/素材路径/吊牌面料成分/整体面料成分"
                "（top_* / bot_* 各一份）；"
                "**共同生效**一列：尺寸/主图1-5模板/视频图2-5模板/主图火焰组件/SKU火焰组件/备注。"
                "编号 套装S0001 起，与纯数字需求号区分。新建页 1900px 宽，两列各占一半。"
                "删除走软删（deleted_at）。"},
    "E275": {
        "mode": "code",
        "impl": "psrun/detail_windows.py: detect_windows() / build() / list_detail_photos()；"
                "psrun/suite.py: _detail_windows_tpl() + run_step kind=detail",
        "note": "**主图1–5 都能套**细节窗口模板（SS10 这类，4 个「领口/袖口/口袋/后领_固定显示窗口」）；"
                "主图1 在 make_pipeline_steps 开头判、主图2–5 在 SS 分支前判。"
                "素材 `主图N (1)…(N)` 按**序号固定映射**：1→领口、2→袖口、3→口袋、4→后领"
                "（窗口顺序按画面位置：先上后下、先左后右）。套版=替换内容后按窗口**高**等比 cover、"
                "水平居中，左右超出由窗口蒙版裁。"
                "**判据**：模板含「固定显示窗口」组**且组名不含「配色」**才算细节模板 —— "
                "SS04 这类颜色拼图也有「配色0N_固定显示窗口」，不排除会误判。"},
}


def get(code):
    """按编号取登记项；没有登记返回 None。"""
    return RULES.get(str(code or "").strip())


def summary():
    """按 mode 统计，供后台/索引核对。"""
    cnt = {}
    for it in RULES.values():
        cnt[it["mode"]] = cnt.get(it["mode"], 0) + 1
    return cnt
