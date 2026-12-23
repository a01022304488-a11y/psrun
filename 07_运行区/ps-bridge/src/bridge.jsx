// ps-suite bridge for Adobe Photoshop
// 统一入口：__psRun(cmd, paramsJson) -> 返回 JSON 字符串
// 由 Python 侧通过 COM app.DoJavaScript() 调用
// 遵循 ExtendScript ES3 语法，不使用 JSON / const / let / 箭头函数

var PSB = {};

// ---------- JSON ----------
PSB.esc = function (s) {
  s = String(s === null || s === undefined ? "" : s);
  var out = '"';
  for (var i = 0; i < s.length; i++) {
    var c = s.charAt(i);
    var code = s.charCodeAt(i);
    if (c === '"') out += '\\"';
    else if (c === '\\') out += '\\\\';
    else if (c === '\n') out += '\\n';
    else if (c === '\r') out += '\\r';
    else if (c === '\t') out += '\\t';
    else if (code < 32) out += '\\u' + ('0000' + code.toString(16)).slice(-4);
    else out += c;
  }
  return out + '"';
};

PSB.j = function (v) {
  if (v === null || v === undefined) return 'null';
  var t = typeof v;
  if (t === 'number') return isFinite(v) ? String(Math.round(v * 10000) / 10000) : 'null';
  if (t === 'boolean') return v ? 'true' : 'false';
  if (t === 'string') return PSB.esc(v);
  if (v instanceof Array) {
    var a = [];
    for (var i = 0; i < v.length; i++) a.push(PSB.j(v[i]));
    return '[' + a.join(',') + ']';
  }
  var o = [];
  for (var k in v) {
    if (v.hasOwnProperty(k) && v[k] !== undefined) o.push(PSB.esc(k) + ':' + PSB.j(v[k]));
  }
  return '{' + o.join(',') + '}';
};

PSB.parse = function (s) {
  if (!s) return {};
  try { return eval('(' + s + ')'); } catch (e) { return {}; }
};

PSB.ok = function (extra) {
  var o = { ok: true };
  for (var k in extra) if (extra.hasOwnProperty(k)) o[k] = extra[k];
  return PSB.j(o);
};

PSB.fail = function (msg) {
  return PSB.j({ ok: false, error: String(msg) });
};

// ---------- units / colors ----------
PSB.px = function (u) {
  try { return Math.round(u.as('px') * 100) / 100; } catch (e) { return null; }
};

PSB.rgbHex = function (col) {
  try {
    var r = Math.round(col.rgb.red), g = Math.round(col.rgb.green), b = Math.round(col.rgb.blue);
    var h = function (n) { var s = n.toString(16).toUpperCase(); return s.length < 2 ? '0' + s : s; };
    return h(r) + h(g) + h(b);
  } catch (e) { return null; }
};

PSB.hexToRgb = function (hex) {
  hex = String(hex).replace('#', '');
  if (hex.length === 3) hex = hex.charAt(0) + hex.charAt(0) + hex.charAt(1) + hex.charAt(1) + hex.charAt(2) + hex.charAt(2);
  return {
    r: parseInt(hex.substring(0, 2), 16),
    g: parseInt(hex.substring(2, 4), 16),
    b: parseInt(hex.substring(4, 6), 16)
  };
};

// ---------- smart object ----------
PSB.smartTransform = function (lyr) {
  try { PSB.selectLayer(lyr); } catch (e) {}
  var out = null;
  // 取法一：以「目标图层」引用取（社区通行做法，要求图层已选中）
  try {
    var r1 = new ActionReference();
    r1.putEnumerated(charIDToTypeID('Lyr '), charIDToTypeID('Ordn'), charIDToTypeID('Trgt'));
    out = PSB.readSmartMore(executeActionGet(r1));
  } catch (e1) { out = null; }
  // 取法二：按 property 精确取出
  if (!out) {
    try {
      var r2 = new ActionReference();
      r2.putProperty(stringIDToTypeID('property'), stringIDToTypeID('smartObjectMore'));
      r2.putIdentifier(charIDToTypeID('Lyr '), lyr.id);
      out = PSB.readSmartMore(executeActionGet(r2));
    } catch (e2) { out = null; }
  }
  // 取法三：按图层 ID 取整体描述符
  if (!out) {
    try {
      var r3 = new ActionReference();
      r3.putIdentifier(charIDToTypeID('Lyr '), lyr.id);
      out = PSB.readSmartMore(executeActionGet(r3));
    } catch (e3) { out = null; }
  }
  return out;
};

PSB.readSmartMore = function (desc) {
  if (!desc) return null;
  var key = stringIDToTypeID('smartObjectMore');
  if (!desc.hasKey(key)) return null;
  var more;
  try { more = desc.getObjectValue(key); } catch (e) { return null; }
  var out = {};

  // size 是 descriptor {width, height}，即智能对象内容的原始像素尺寸
  try {
    var sKey = stringIDToTypeID('size');
    if (more.hasKey(sKey)) {
      var sz = more.getObjectValue(sKey);
      var wK = stringIDToTypeID('width'), hK = stringIDToTypeID('height');
      if (sz.hasKey(wK)) out.width = sz.getDouble(wK);
      if (sz.hasKey(hK)) out.height = sz.getDouble(hK);
    }
  } catch (e) {}

  // transform 是 ActionList（不是 descriptor），含 8 个 double：
  // 内容是「智能对象内容框的四个角」，顺序为 左上、右上、右下、左下 各 (x, y)。
  // 这是不受图层蒙版影响的真实放置范围——窗口蒙版只会缩小 layer.bounds，
  // 不会改变这里，因此判断等比适配必须用本字段而非 bounds。
  try {
    var tKey = stringIDToTypeID('transform');
    if (more.hasKey(tKey)) {
      var lst = more.getList(tKey);
      var v = [];
      for (var i = 0; i < lst.count; i++) {
        try { v.push(lst.getDouble(i)); } catch (e) { v.push(null); }
      }
      out.transformRaw = v;
      if (v.length >= 8) {
        out.corners = {
          topLeft: [v[0], v[1]],
          topRight: [v[2], v[3]],
          bottomRight: [v[4], v[5]],
          bottomLeft: [v[6], v[7]]
        };
        out.placedWidth = Math.round(Math.abs(v[2] - v[0]) * 100) / 100;
        out.placedHeight = Math.round(Math.abs(v[7] - v[1]) * 100) / 100;
        out.placedBounds = [v[0], v[1], v[2], v[7]];
        if (out.width) out.scaleX = Math.round(out.placedWidth / out.width * 100000) / 100000;
        if (out.height) out.scaleY = Math.round(out.placedHeight / out.height * 100000) / 100000;
        out.uniformScale = (out.scaleX !== undefined && out.scaleY !== undefined)
          ? Math.abs(out.scaleX - out.scaleY) < 0.002 : null;
      }
    }
  } catch (e) {}

  // placed / ID 是 UUID 字符串
  try { if (more.hasKey(stringIDToTypeID('placed'))) out.placed = more.getString(stringIDToTypeID('placed')); } catch (e) {}
  try { if (more.hasKey(stringIDToTypeID('ID'))) out.placedId = more.getString(stringIDToTypeID('ID')); } catch (e) {}

  return out;
};

// ---------- describe ----------
PSB.describe = function (lyr, path) {
  var o = { id: lyr.id, name: String(lyr.name), path: path, type: String(lyr.typename) };
  try { o.visible = lyr.visible; } catch (e) {}
  try { o.opacity = lyr.opacity; } catch (e) {}
  try { o.blendMode = String(lyr.blendMode); } catch (e) {}
  try { o.hasMask = lyr.hasVectorMask || false; } catch (e) {}
  try {
    var b = lyr.bounds;
    if (b && b.length === 4) o.bounds = [PSB.px(b[0]), PSB.px(b[1]), PSB.px(b[2]), PSB.px(b[3])];
  } catch (e) {}
  if (lyr.typename === 'ArtLayer') {
    var kind = null;
    try { kind = String(lyr.kind); } catch (e) {}
    o.kind = kind;
    if (kind === 'LayerKind.TEXT') {
      try { o.text = String(lyr.textItem.contents); } catch (e) {}
      try { o.font = String(lyr.textItem.font); } catch (e) {}
      try { o.sizePt = Math.round(lyr.textItem.size.as('pt') * 1000) / 1000; } catch (e) {}
      try { o.tracking = lyr.textItem.tracking; } catch (e) {}
      try { o.justification = String(lyr.textItem.justification); } catch (e) {}
      try { o.colorHex = PSB.rgbHex(lyr.textItem.color); } catch (e) {}
      try { o.fauxBold = lyr.textItem.fauxBold; } catch (e) {}
      try { o.fauxItalic = lyr.textItem.fauxItalic; } catch (e) {}
    } else if (kind === 'LayerKind.SMARTOBJECT') {
      try { o.smartFile = lyr.smartObject && lyr.smartObject.fileReference ? String(lyr.smartObject.fileReference) : null; } catch (e) {}
      try { o.smartLinked = lyr.smartObject ? lyr.smartObject.isLinked : null; } catch (e) {}
      try { o.transform = PSB.smartTransform(lyr); } catch (e) {}
    }
  }
  return o;
};

PSB.walk = function (container, prefix, out, depth, maxDepth) {
  var layers;
  try { layers = container.layers; } catch (e) { return; }
  for (var i = 0; i < layers.length; i++) {
    var lyr = layers[i];
    var p = prefix ? (prefix + '/' + lyr.name) : String(lyr.name);
    out.push(PSB.describe(lyr, p));
    if (String(lyr.typename) === 'LayerSet' && depth < maxDepth) {
      PSB.walk(lyr, p, out, depth + 1, maxDepth);
    }
  }
};

// ---------- layer finding ----------
// 支持：完整路径 / 图层名 / 路径末段，容忍多余空格与「（可编辑）」后缀省略
PSB.norm = function (s) {
  return String(s === null || s === undefined ? '' : s)
    .replace(/\uFF08/g, '(').replace(/\uFF09/g, ')')
    .replace(/\s+/g, '').toLowerCase();
};

PSB.findIn = function (container, wanted, prefix) {
  var layers;
  try { layers = container.layers; } catch (e) { return null; }
  var w = PSB.norm(wanted);
  // 第一轮：精确匹配 path 或 name
  for (var i = 0; i < layers.length; i++) {
    var lyr = layers[i];
    var p = prefix ? (prefix + '/' + lyr.name) : String(lyr.name);
    if (PSB.norm(p) === w || PSB.norm(lyr.name) === w) return { layer: lyr, path: p };
    if (String(lyr.typename) === 'LayerSet') {
      var hit = PSB.findIn(lyr, wanted, p);
      if (hit) return hit;
    }
  }
  return null;
};

PSB.findFuzzy = function (container, wanted, prefix) {
  var layers;
  try { layers = container.layers; } catch (e) { return null; }
  var w = PSB.norm(wanted);
  for (var i = 0; i < layers.length; i++) {
    var lyr = layers[i];
    var p = prefix ? (prefix + '/' + lyr.name) : String(lyr.name);
    var np = PSB.norm(p), nn = PSB.norm(lyr.name);
    if (np.indexOf(w) >= 0 || nn.indexOf(w) >= 0) return { layer: lyr, path: p };
    if (String(lyr.typename) === 'LayerSet') {
      var hit = PSB.findFuzzy(lyr, wanted, p);
      if (hit) return hit;
    }
  }
  return null;
};

PSB.resolve = function (doc, key) {
  if (!key) return null;
  var hit = PSB.findIn(doc, key, '');
  if (!hit) hit = PSB.findFuzzy(doc, key, '');
  return hit;
};

PSB.selectLayer = function (lyr) {
  var ref = new ActionReference();
  ref.putIdentifier(charIDToTypeID('Lyr '), lyr.id);
  var d = new ActionDescriptor();
  d.putReference(charIDToTypeID('null'), ref);
  d.putBoolean(charIDToTypeID('MkVs'), false);
  executeAction(charIDToTypeID('slct'), d, DialogModes.NO);
};

PSB.activeDoc = function () {
  if (app.documents.length === 0) throw new Error('没有打开的文档');
  return app.activeDocument;
};

// ---------- transform infrastructure ----------
// 锚点映射：实测 PS 27 的 Trnf 命令中 quadCenterState 的语义
// （QCSCorner0..3 依次为 左上 / 右上 / 右下 / 左下）
PSB.ANCHOR_QUAD = {
  center: 'QCSAverage', middle_center: 'QCSAverage',
  top_left: 'QCSCorner0', top_right: 'QCSCorner1',
  bottom_right: 'QCSCorner2', bottom_left: 'QCSCorner3'
};

PSB.boundsOf = function (lyr) {
  try {
    var b = lyr.bounds;
    if (!b || b.length !== 4) return null;
    var out = [PSB.px(b[0]), PSB.px(b[1]), PSB.px(b[2]), PSB.px(b[3])];
    for (var i = 0; i < 4; i++) { if (out[i] === null) return null; }
    return out;
  } catch (e) { return null; }
};

// 相对百分比缩放：Trnf 基于「当前尺寸」按比例变换，非绝对尺寸
PSB.scaleLayer = function (lyr, pctX, pctY, quad) {
  var d = new ActionDescriptor();
  var ref = new ActionReference();
  ref.putIdentifier(charIDToTypeID('Lyr '), lyr.id);
  d.putReference(charIDToTypeID('null'), ref);
  d.putEnumerated(stringIDToTypeID('freeTransformCenterState'),
                  stringIDToTypeID('quadCenterState'),
                  stringIDToTypeID(quad || 'QCSAverage'));
  d.putUnitDouble(charIDToTypeID('Wdth'), charIDToTypeID('#Prc'), pctX);
  d.putUnitDouble(charIDToTypeID('Hght'), charIDToTypeID('#Prc'), pctY);
  executeAction(charIDToTypeID('Trnf'), d, DialogModes.NO);
};

PSB.moveLayer = function (lyr, dx, dy) {
  if (!dx && !dy) return;
  lyr.translate(new UnitValue(Number(dx || 0), 'px'), new UnitValue(Number(dy || 0), 'px'));
};

// 蒙版探测：套版前必须确认「图片层是否被蒙版固定」
PSB.maskInfo = function (lyr) {
  var out = { hasLayerMask: false, hasVectorMask: false };
  try { out.hasLayerMask = !!lyr.hasLayerMask; } catch (e) {}
  try { out.hasVectorMask = !!lyr.hasVectorMask; } catch (e) {}
  try { out.layerMaskLinked = lyr.layerMaskLinked; } catch (e) {}
  try { out.vectorMaskLinked = lyr.vectorMaskLinked; } catch (e) {}
  try { out.vectorMaskDensity = lyr.vectorMaskDensity; } catch (e) {}
  try { out.vectorMaskFeather = lyr.vectorMaskFeather; } catch (e) {}
  try {
    if (lyr.typename === 'ArtLayer' && lyr.grouped) out.clipped = true;
  } catch (e) {}
  return out;
};

// ---------- commands ----------
PSB.cmd_info = function (p) {
  var doc = PSB.activeDoc();
  var out = { name: String(doc.name), width: PSB.px(doc.width), height: PSB.px(doc.height) };
  try { out.resolution = Math.round(doc.resolution) ; } catch (e) {}
  try { out.mode = String(doc.mode); } catch (e) {}
  try { out.path = String(doc.fullName.fsName); } catch (e) {}
  try { out.layerCount = doc.layers.length; } catch (e) {}
  try { out.saved = !doc.saved; } catch (e) {}
  return PSB.ok(out);
};

PSB.cmd_tree = function (p) {
  var doc = PSB.activeDoc();
  var out = [];
  var maxDepth = (p && p.max_depth !== undefined) ? p.max_depth : 8;
  PSB.walk(doc, '', out, 0, maxDepth);
  return PSB.ok({ document: String(doc.name), count: out.length, layers: out });
};

PSB.cmd_find = function (p) {
  var doc = PSB.activeDoc();
  var hit = PSB.resolve(doc, p.key);
  if (!hit) return PSB.fail('未找到图层：' + p.key);
  return PSB.ok({ layer: PSB.describe(hit.layer, hit.path) });
};

PSB.cmd_set_text = function (p) {
  var doc = PSB.activeDoc();
  var hit = PSB.resolve(doc, p.key);
  if (!hit) return PSB.fail('未找到图层：' + p.key);
  var lyr = hit.layer;
  if (String(lyr.kind) !== 'LayerKind.TEXT') return PSB.fail('目标不是文字图层：' + hit.path);
  PSB.selectLayer(lyr);
  var before = { text: String(lyr.textItem.contents), font: String(lyr.textItem.font), sizePt: lyr.textItem.size.as('pt') };
  if (p.text !== undefined && p.text !== null) lyr.textItem.contents = String(p.text);
  if (p.font) { try { lyr.textItem.font = String(p.font); } catch (e) {} }
  if (p.size_pt !== undefined && p.size_pt !== null) { try { lyr.textItem.size = new UnitValue(Number(p.size_pt), 'pt'); } catch (e) {} }
  if (p.tracking !== undefined && p.tracking !== null) { try { lyr.textItem.tracking = Number(p.tracking); } catch (e) {} }
  if (p.color_hex) {
    try {
      var rgb = PSB.hexToRgb(p.color_hex);
      var c = lyr.textItem.color;
      c.rgb.red = rgb.r; c.rgb.green = rgb.g; c.rgb.blue = rgb.b;
      lyr.textItem.color = c;
    } catch (e) {}
  }
  if (p.justification) {
    try {
      var jm = { left: Justification.LEFT, center: Justification.CENTER, right: Justification.RIGHT, justify: Justification.FULLJUSTIFYLASTLINELEFT };
      var jv = jm[String(p.justification).toLowerCase()];
      if (jv !== undefined) lyr.textItem.justification = jv;
    } catch (e) {}
  }
  if (p.faux_italic !== undefined) { try { lyr.textItem.fauxItalic = !!p.faux_italic; } catch (e) {} }
  if (p.faux_bold !== undefined) { try { lyr.textItem.fauxBold = !!p.faux_bold; } catch (e) {} }
  var after = { text: String(lyr.textItem.contents), font: String(lyr.textItem.font), sizePt: Math.round(lyr.textItem.size.as('pt') * 1000) / 1000 };
  var b = lyr.bounds;
  after.bounds = [PSB.px(b[0]), PSB.px(b[1]), PSB.px(b[2]), PSB.px(b[3])];
  return PSB.ok({ path: hit.path, before: before, after: after });
};

PSB.cmd_replace_smart = function (p) {
  var doc = PSB.activeDoc();
  var hit = PSB.resolve(doc, p.key);
  if (!hit) return PSB.fail('未找到图层：' + p.key);
  var lyr = hit.layer;
  if (String(lyr.kind) !== 'LayerKind.SMARTOBJECT') return PSB.fail('目标不是智能对象：' + hit.path);
  var f = new File(p.image);
  if (!f.exists) return PSB.fail('图片不存在：' + p.image);
  var beforeT = null;
  try { beforeT = PSB.smartTransform(lyr); } catch (e) {}
  PSB.selectLayer(lyr);
  var idReplace = stringIDToTypeID('placedLayerReplaceContents');
  var d = new ActionDescriptor();
  d.putPath(charIDToTypeID('null'), f);
  executeAction(idReplace, d, DialogModes.NO);
  // 重新定位图层（替换后对象引用可能失效）
  var again = PSB.resolve(doc, hit.path);
  var res = { path: hit.path, image: p.image, replaced: true };
  if (again) {
    try { res.transformAfter = PSB.smartTransform(again.layer); } catch (e) {}
    try {
      var b = again.layer.bounds;
      res.bounds = [PSB.px(b[0]), PSB.px(b[1]), PSB.px(b[2]), PSB.px(b[3])];
    } catch (e) {}
  }
  res.transformBefore = beforeT;
  return PSB.ok(res);
};

PSB.cmd_set_visible = function (p) {
  var doc = PSB.activeDoc();
  var hit = PSB.resolve(doc, p.key);
  if (!hit) return PSB.fail('未找到图层：' + p.key);
  hit.layer.visible = !!p.visible;
  return PSB.ok({ path: hit.path, visible: hit.layer.visible });
};

PSB.cmd_transform = function (p) {
  var doc = PSB.activeDoc();
  var hit = PSB.resolve(doc, p.key);
  if (!hit) return PSB.fail('未找到图层：' + p.key);
  var lyr = hit.layer;
  PSB.selectLayer(lyr);
  var before = PSB.boundsOf(lyr);
  var quad = PSB.ANCHOR_QUAD[String(p.anchor || 'center')] || 'QCSAverage';
  var base = (p.percent === undefined || p.percent === null) ? 100 : Number(p.percent);
  var px = (p.percent_x === undefined || p.percent_x === null) ? base : Number(p.percent_x);
  var py = (p.percent_y === undefined || p.percent_y === null) ? base : Number(p.percent_y);
  var dx = Number(p.dx || 0), dy = Number(p.dy || 0);
  if (px <= 0 || py <= 0) return PSB.fail('缩放百分比必须大于 0（收到 ' + px + ' x ' + py + '）');
  if (px !== 100 || py !== 100) PSB.scaleLayer(lyr, px, py, quad);
  if (dx !== 0 || dy !== 0) PSB.moveLayer(lyr, dx, dy);
  var again = PSB.resolve(doc, hit.path);
  var tgt = again ? again.layer : lyr;
  var out = {
    path: hit.path,
    anchor: quad,
    scalePercent: [px, py],
    offset: [dx, dy],
    boundsBefore: before,
    boundsAfter: PSB.boundsOf(tgt)
  };
  try { out.smartAfter = PSB.smartTransform(tgt); } catch (e) {}
  return PSB.ok(out);
};

// 按目标框等比适配智能对象（套版核心动作）
// p.key 目标图层；p.box = [x1,y1,x2,y2] 或由 p.from_layer 指定窗口图层
// p.mode = 'cover'(铺满，默认) | 'contain'(完整放入)
// p.align = 'center'(默认) | 'top' | 'bottom' | 'left' | 'right' | 'top_left' ...
PSB.cmd_fit_to_box = function (p) {
  var doc = PSB.activeDoc();
  var hit = PSB.resolve(doc, p.key);
  if (!hit) return PSB.fail('未找到图层：' + p.key);
  var lyr = hit.layer;

  // --- 解析目标框 ---
  var box = null;
  if (p.from_layer) {
    var win = PSB.resolve(doc, p.from_layer);
    if (!win) return PSB.fail('未找到窗口图层：' + p.from_layer);
    box = PSB.boundsOf(win.layer);
    if (!box) return PSB.fail('窗口图层无有效边界：' + p.from_layer);
  } else if (p.box && p.box.length === 4) {
    box = [Number(p.box[0]), Number(p.box[1]), Number(p.box[2]), Number(p.box[3])];
  }
  if (!box) return PSB.fail('缺少目标框（box 或 from_layer）');
  var bx1 = Math.min(box[0], box[2]), by1 = Math.min(box[1], box[3]);
  var bx2 = Math.max(box[0], box[2]), by2 = Math.max(box[1], box[3]);
  var bw = bx2 - bx1, bh = by2 - by1;
  if (bw <= 0 || bh <= 0) return PSB.fail('目标框尺寸无效');

  // --- 读取智能对象内容的真实放置尺寸（不受蒙版影响）---
  var info = PSB.smartTransform(lyr);
  var curW = (info && info.placedWidth) ? info.placedWidth : null;
  var curH = (info && info.placedHeight) ? info.placedHeight : null;
  if (!curW || !curH) {
    var bb = PSB.boundsOf(lyr);
    if (!bb) return PSB.fail('无法取得图层尺寸');
    curW = bb[2] - bb[0]; curH = bb[3] - bb[1];
  }

  var mode = String(p.mode || 'cover').toLowerCase();
  var s = (mode === 'contain') ? Math.min(bw / curW, bh / curH) : Math.max(bw / curW, bh / curH);
  if (p.extra_scale !== undefined && p.extra_scale !== null) s = s * Number(p.extra_scale);

  // 缩放：以左上角为锚点，便于随后精确对齐
  PSB.selectLayer(lyr);
  PSB.scaleLayer(lyr, s * 100, s * 100, 'QCSCorner0');

  // --- 对齐：按缩放后的真实四角计算平移 ---
  var after = PSB.resolve(doc, hit.path);
  var tgt = after ? after.layer : lyr;
  var info2 = PSB.smartTransform(tgt);
  var nb = (info2 && info2.placedBounds) ? info2.placedBounds : PSB.boundsOf(tgt);
  if (!nb) return PSB.fail('缩放后无法取得边界');
  var nw = nb[2] - nb[0], nh = nb[3] - nb[1];

  var align = String(p.align || 'center').toLowerCase();
  var ax = 0.5, ay = 0.5;
  if (align.indexOf('left') >= 0) ax = 0;
  else if (align.indexOf('right') >= 0) ax = 1;
  if (align.indexOf('top') >= 0) ay = 0;
  else if (align.indexOf('bottom') >= 0) ay = 1;
  var dx = (bx1 + (bw - nw) * ax) - nb[0];
  var dy = (by1 + (bh - nh) * ay) - nb[1];
  if (p.offset_x !== undefined && p.offset_x !== null) dx += Number(p.offset_x);
  if (p.offset_y !== undefined && p.offset_y !== null) dy += Number(p.offset_y);

  PSB.moveLayer(tgt, dx, dy);

  var fin = PSB.resolve(doc, hit.path);
  var fl = fin ? fin.layer : tgt;
  var res = {
    path: hit.path,
    box: [bx1, by1, bx2, by2],
    mode: mode,
    align: align,
    scale: Math.round(s * 100000) / 100000,
    contentBefore: [curW, curH],
    contentAfter: [Math.round(nw * 100) / 100, Math.round(nh * 100) / 100],
    offsetApplied: [Math.round(dx * 100) / 100, Math.round(dy * 100) / 100],
    boundsBefore: PSB.boundsOf(lyr),
    boundsAfter: PSB.boundsOf(fl)
  };
  try { res.smartAfter = PSB.smartTransform(fl); } catch (e) {}
  return PSB.ok(res);
};

// E276（2026-12-20 1000256 主图4）：显式按文档名取目标文档，别信app.activeDocument——
// 跑图期间用户/别的动作切了 PS 窗口，会把别人的模板文档存成当前交付件。
PSB.pickDoc = function (p) {
  var nm = (p && p.name) ? String(p.name) : '';
  if (!nm) return PSB.activeDoc();
  var d = app.documents.getByName(nm);
  app.activeDocument = d;
  return d;
};

PSB.cmd_export = function (p) {
  var doc = PSB.pickDoc(p);
  var opts = new ExportOptionsSaveForWeb();
  opts.format = (String(p.fmt || 'jpg').toLowerCase() === 'png') ? SaveDocumentType.PNG : SaveDocumentType.JPEG;
  opts.quality = (p.quality !== undefined) ? Number(p.quality) : 100;
  var f = new File(p.out_path);
  doc.exportDocument(f, ExportType.SAVEFORWEB, opts);
  return PSB.ok({ path: String(f.fsName), format: String(p.fmt || 'jpg') });
};

PSB.cmd_save_as = function (p) {
  var doc = PSB.pickDoc(p);
  var f = new File(p.out_path);
  var o = new PhotoshopSaveOptions();
  o.layers = true;
  o.embedColorProfile = true;
  doc.saveAs(f, o, true, Extension.LOWERCASE);
  return PSB.ok({ path: String(f.fsName) });
};

PSB.cmd_open = function (p) {
  var f = new File(p.path);
  if (!f.exists) return PSB.fail('文件不存在：' + p.path);
  var doc = app.open(f);
  return PSB.ok({ name: String(doc.name), width: PSB.px(doc.width), height: PSB.px(doc.height) });
};

PSB.cmd_close = function (p) {
  var doc = PSB.pickDoc(p);
  var name = String(doc.name);
  doc.close((p && p.save) ? SaveOptions.SAVECHANGES : SaveOptions.DONOTSAVECHANGES);
  return PSB.ok({ closed: name });
};

// 调试用：打印某图层描述符的全部键名与类型
PSB.cmd_desc = function (p) {
  var doc = PSB.activeDoc();
  var hit = PSB.resolve(doc, p.key);
  if (!hit) return PSB.fail('未找到图层：' + p.key);
  PSB.selectLayer(hit.layer);
  var ref = new ActionReference();
  ref.putEnumerated(charIDToTypeID('Lyr '), charIDToTypeID('Ordn'), charIDToTypeID('Trgt'));
  var d = executeActionGet(ref);
  var keys = [];
  for (var i = 0; i < d.count; i++) {
    var k = d.getKey(i);
    keys.push(typeIDToStringID(k) + ':' + d.getType(k));
  }
  var out = { path: hit.path, keyCount: d.count, keys: keys };
  var soKey = stringIDToTypeID('smartObjectMore');
  if (d.hasKey(soKey)) {
    var more = d.getObjectValue(soKey);
    var mk = [];
    for (var j = 0; j < more.count; j++) {
      var k2 = more.getKey(j);
      mk.push(typeIDToStringID(k2) + ':' + more.getType(k2));
    }
    out.smartObjectMoreKeys = mk;
    var tKey = stringIDToTypeID('transform');
    if (more.hasKey(tKey)) {
      var t = more.getObjectValue(tKey);
      var tk = [];
      for (var m = 0; m < t.count; m++) {
        tk.push(typeIDToStringID(t.getKey(m)) + '=' + t.getDouble(t.getKey(m)));
      }
      out.transform = tk;
    }
  }
  return PSB.ok(out);
};

PSB.cmd_mask_info = function (p) {
  var doc = PSB.activeDoc();
  var hit = PSB.resolve(doc, p.key);
  if (!hit) return PSB.fail('未找到图层：' + p.key);
  var out = PSB.maskInfo(hit.layer);
  out.path = hit.path;
  out.bounds = PSB.boundsOf(hit.layer);
  try { out.kind = String(hit.layer.kind); } catch (e) {}
  try { out.parent = (hit.layer.parent && hit.layer.parent.typename === 'LayerSet') ? String(hit.layer.parent.name) : null; } catch (e) {}
  return PSB.ok(out);
};

// 解除图层与其蒙版的联动，防止缩放图片时把固定窗口一起缩放
PSB.cmd_unlink_mask = function (p) {
  var doc = PSB.activeDoc();
  var hit = PSB.resolve(doc, p.key);
  if (!hit) return PSB.fail('未找到图层：' + p.key);
  var lyr = hit.layer;
  var before = PSB.maskInfo(lyr);
  try { if (before.hasLayerMask) lyr.layerMaskLinked = false; } catch (e) {}
  try { if (before.hasVectorMask) lyr.vectorMaskLinked = false; } catch (e) {}
  return PSB.ok({ path: hit.path, before: before, after: PSB.maskInfo(lyr) });
};

PSB.cmd_select = function (p) {
  var doc = PSB.activeDoc();
  var hit = PSB.resolve(doc, p.key);
  if (!hit) return PSB.fail('未找到图层：' + p.key);
  PSB.selectLayer(hit.layer);
  return PSB.ok({ path: hit.path, id: hit.layer.id });
};

PSB.cmd_rename = function (p) {
  var doc = PSB.activeDoc();
  var hit = PSB.resolve(doc, p.key);
  if (!hit) return PSB.fail('未找到图层：' + p.key);
  if (!p.name) return PSB.fail('缺少 name 参数');
  var oldName = String(hit.layer.name);
  hit.layer.name = String(p.name);
  return PSB.ok({ path: hit.path, oldName: oldName, newName: String(hit.layer.name) });
};

PSB.cmd_duplicate = function (p) {
  var doc = PSB.activeDoc();
  var hit = PSB.resolve(doc, p.key);
  if (!hit) return PSB.fail('未找到图层：' + p.key);
  var copy = hit.layer.duplicate();
  if (p.name) copy.name = String(p.name);
  return PSB.ok({ sourcePath: hit.path, newName: String(copy.name), newId: copy.id });
};

// 置入图片文件为一个新的智能对象图层
PSB.cmd_place_image = function (p) {
  PSB.activeDoc();
  var f = new File(p.image);
  if (!f.exists) return PSB.fail('图片不存在：' + p.image);
  var beforeCount = app.activeDocument.artLayers.length;
  var desc = new ActionDescriptor();
  var ref = new ActionReference();
  ref.putEnumerated(charIDToTypeID('Lyr '), charIDToTypeID('Ordn'), charIDToTypeID('Trgt'));
  desc.putReference(charIDToTypeID('null'), ref);
  desc.putPath(charIDToTypeID('file'), f);
  executeAction(charIDToTypeID('Plc '), desc, DialogModes.NO);
  var lyr = app.activeDocument.activeLayer;
  if (p.name) { try { lyr.name = String(p.name); } catch (e) {} }
  var out = { name: String(lyr.name), id: lyr.id, bounds: PSB.boundsOf(lyr) };
  try { out.smart = PSB.smartTransform(lyr); } catch (e) {}
  return PSB.ok(out);
};

// 批量导出多规格：每次复制文档副本 → 缩放 → 导出 → 关闭副本，原文档不受影响
PSB.cmd_export_batch = function (p) {
  var doc = PSB.activeDoc();
  var outDir = new Folder(String(p.out_dir));
  if (!outDir.exists) outDir.create();
  var specs = p.specs || [];
  if (!specs.length) return PSB.fail('specs 为空');
  var baseName = p.name || String(doc.name).replace(/\.psd$/i, '');
  var results = [];
  for (var i = 0; i < specs.length; i++) {
    var s = specs[i];
    var tag = String(s.suffix !== undefined ? s.suffix : (s.width || ('v' + i)));
    var ext = (String(s.fmt || p.fmt || 'jpg').toLowerCase() === 'png') ? 'png' : 'jpg';
    var dup = null;
    try {
      dup = doc.duplicate(baseName + '__' + tag, false);
      if (s.width && Number(s.width) > 0) {
        var tw = Number(s.width);
        var th = s.height ? Number(s.height) : Math.round(tw * dup.height.as('px') / dup.width.as('px'));
        dup.resizeImage(new UnitValue(tw, 'px'), new UnitValue(th, 'px'), null, ResampleMethod.BICUBIC);
      }
      var f = new File(outDir.fsName + '/' + baseName + '_' + tag + '.' + ext);
      var opts = new ExportOptionsSaveForWeb();
      opts.format = (ext === 'png') ? SaveDocumentType.PNG : SaveDocumentType.JPEG;
      opts.quality = (s.quality !== undefined) ? Number(s.quality)
                   : ((p.quality !== undefined) ? Number(p.quality) : 100);
      if (ext === 'jpg') { try { opts.optimized = true; } catch (e) {} }
      dup.exportDocument(f, ExportType.SAVEFORWEB, opts);
      if (!f.exists) throw new Error('导出后文件未生成');
      results.push({ tag: tag, path: String(f.fsName), width: PSB.px(dup.width), height: PSB.px(dup.height), bytes: Number(f.length) });
    } catch (e) {
      results.push({ tag: tag, error: (e && e.message) ? e.message : String(e) });
    } finally {
      if (dup) { try { dup.close(SaveOptions.DONOTSAVECHANGES); } catch (e2) {} }
    }
  }
  return PSB.ok({ out_dir: String(outDir.fsName), base: baseName, results: results });
};

// 切换活动文档（COM 的 Document 没有 Activate 方法，必须走 ExtendScript）
PSB.cmd_activate = function (p) {
  var doc = null;
  if (p.index !== undefined && p.index !== null) {
    var idx = Number(p.index);
    if (idx >= 0 && idx < app.documents.length) doc = app.documents[idx];
  }
  if (!doc && p.name) {
    for (var i = 0; i < app.documents.length; i++) {
      if (String(app.documents[i].name) === String(p.name)) { doc = app.documents[i]; break; }
    }
  }
  if (!doc && p.path) {
    var want = String(p.path).replace(/\\/g, '/').toLowerCase();
    for (var j = 0; j < app.documents.length; j++) {
      var full = '';
      try { full = String(app.documents[j].fullName.fsName).replace(/\\/g, '/').toLowerCase(); } catch (e) {}
      if (full === want) { doc = app.documents[j]; break; }
    }
  }
  if (!doc) return PSB.fail('未找到已打开的文档：' + (p.name || p.path || p.index));
  app.activeDocument = doc;
  return PSB.ok({ name: String(app.activeDocument.name) });
};

PSB.cmd_run_jsx = function (p) {
  var r = eval(String(p.code));
  return PSB.ok({ result: (r === undefined || r === null) ? null : String(r) });
};

// ---------- dispatcher ----------
function __psRun(cmd, paramsJson) {
  try {
    var params = PSB.parse(paramsJson);
    var fn = PSB['cmd_' + cmd];
    if (!fn) return PSB.fail('未知命令：' + cmd);
    return fn(params);
  } catch (e) {
    return PSB.fail((e && e.message) ? e.message : String(e));
  }
}
