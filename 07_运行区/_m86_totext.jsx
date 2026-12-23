(function () {
    // M86 主标题 pixel 层 → 4 个单字文字层（思源黑体 Heavy）
    // 2026-12-14 厅长：C1 方案（改母版副本），按款换字。
    // 用 run_jsx 执行：参数 1 = 副本 PSD 路径，参数 2 = 4 个字（逗号分隔）
    var args = (typeof arguments !== 'undefined' && arguments.length) ? arguments : [];
    var cfg = {};
    try { cfg = (typeof ARGS !== 'undefined') ? ARGS : {}; } catch (e) { cfg = {}; }
    var FONT = 'SourceHanSansCN-Heavy';
    var COLOR = [24, 24, 24];
    var chars = cfg.chars || ['针', '织', '弯', '刀'];
    var path = cfg.path;
    if (!path) return PSB.fail('缺 path');

    var f = new File(path);
    if (!f.exists) return PSB.fail('文件不存在：' + path);
    var doc = app.open(f);
    var bg = doc.backgroundLayer ? 1 : 0;

    // 找「主标题」层，量字格
    var tgt = null;
    for (var i = 0; i < doc.artLayers.length; i++) {
        var nm = String(doc.artLayers[i].name);
        if (nm.indexOf('主标题') === 0 || nm.indexOf('主标题') >= 0) { tgt = doc.artLayers[i]; break; }
    }
    if (!tgt) return PSB.fail('找不到「主标题」层');
    var b = tgt.bounds;
    var x0 = b[0].as('px'), y0 = b[1].as('px'), x1 = b[2].as('px'), y1 = b[3].as('px');
    var w = x1 - x0, h = y1 - y0;
    var cw = w / 2, chh = h / 2;
    var made = [];

    // 先建新层（在原位置上方），再删旧层
    for (var k = 0; k < 4; k++) {
        var ly = doc.artLayers.add();
        ly.kind = LayerKind.TEXT;
        var t = ly.textItem;
        t.contents = String(chars[k] || '');
        t.font = FONT;
        // 字号：字格高 90%，pt（72dpi 下 1pt≈1px）
        t.size = new UnitValue(chh * 0.92, 'px');
        var col = new SolidColor();
        col.rgb.red = COLOR[0]; col.rgb.green = COLOR[1]; col.rgb.blue = COLOR[2];
        t.color = col;
        t.justification = Justification.CENTER;
        t.tracking = 0;
        t.useAutoLeading = false;
        t.leading = new UnitValue(chh, 'px');
        t.antiAliasMethod = AntiAlias.SHARP;
        // 定位：单元格左上 + 半格（CENTER 居中 → 锚点即中心）
        var cx = x0 + cw * (k % 2) + cw / 2;
        var cy = y0 + chh * Math.floor(k / 2) + chh / 2;
        t.position = [new UnitValue(cx, 'px'), new UnitValue(cy, 'px')];
        ly.name = '标题0' + (k + 1) + '_' + String(chars[k] || '');
        made.push(ly.name);
    }
    tgt.remove();
    doc.save();

    return PSB.ok({ layer: made, box: [x0, y0, x1, y1], sizePx: chh * 0.92 });
})();
