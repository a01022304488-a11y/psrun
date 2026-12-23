"""Move one finished PSD's background image or components, then re-export."""

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
from uuid import uuid4


IMAGE_EXTS = {".jpg", ".jpeg", ".png"}
PAD_PREFIX = "底图位移·背景补边 "
COMPONENT_GROUP = "整体组件"
SHIFT_MODES = ("base", "components")
HERO_NAMES = ("01T_主商品_", "01T_原图（原始像素）", "01B_主图素材（整幅）",
              "01_主图像与背景（嵌入智能对象）", "01_抠图_800（派生）")


def target_info(out, steps, filename, step_files):
    """Resolve an exact delivered file. A color or detail collage has no movable main layer."""
    if not filename or Path(filename).name != filename or any(c in filename for c in "\\/:\x00"):
        return None
    stem, ext = os.path.splitext(filename)
    if ext.lower() not in IMAGE_EXTS:
        return None
    product = re.match(r"^(主图[1-5]|视频图[1-5]|长图|800白底|800透明)(?:$|[_（( ·])", stem)
    part = product.group(1) if product else ""
    exact = [s for s in steps if filename.casefold() in {
        Path(f).name.casefold() for f in step_files(s, out)}]
    if not exact:
        return None
    step = exact[0]
    tpl = str(step.get("tpl") or "").lower()
    label = str(step.get("label") or "")
    sku = label.upper().startswith("SKU") or tpl.startswith("sku")
    if not part and not sku:
        return None
    job = step.get("job") or {}
    photos = job.get("photos") or []
    path = str(photos[0].get("path") or "") if photos else ""
    if part in ("视频图4", "视频图5"):
        collage = (re.fullmatch(r"v[45][st]?(?:_\d+)?", tpl)
                   or any(word in label for word in ("颜色模板", "配色模板", "细节模板", "默认模板"))
                   or (step.get("kind") == "top" and not is_main_path(path)))
        if collage:
            return None
    planned_psd = job.get("out_psd") or step.get("out_psd")
    if planned_psd and Path(planned_psd).suffix.lower() == ".psd":
        psd = Path(out) / Path(planned_psd).name
    else:
        psd = Path(out) / (stem + ".psd")
    if not psd.is_file():
        # 2026-12-21 厅长（1000288 视频图1/长图 没有「位移」按钮）：top_suite 出图时
        # PSD 名是 <图名>.psd（视频图1.psd / 长图.psd），而 suite 建计划写的 out_psd 是
        # <图名>_<母版>_<比例>.psd（top_suite 不产这个名字）→ 回退到 <图名>.psd。
        _fb = Path(out) / (stem + ".psd")
        if _fb.is_file():
            psd = _fb
        else:
            return None
    if not path and step.get("kind") == "minimal" and tpl and (sku or part.startswith("视频图")):
        from minimal import TPL
        slots = (TPL.get(step.get("tpl")) or {}).get("photos") or []
        if slots and (sku or len(slots) == 1):
            candidate = slots[0].get("path", "")
            if is_main_path(candidate):
                path = candidate
    return {"psd": str(psd), "image": str(Path(out) / filename), "main_path": path,
            "sku": sku, "transparent": part == "800透明", "white": part == "800白底"}


def is_main_path(path):
    return (not re.search(r"小图|圆形|配色|领口|袖口|细节|02_独立图片", path)
            and bool(re.search(r"主[图商]|大图|商品原|正面模特|完整模特|上衣商品|主模特", path)))


def layer_path(layer):
    names = [layer.name]
    while layer.parent is not None and layer.parent.kind != "psdimage":
        layer = layer.parent
        names.append(layer.name)
    return tuple(reversed(names))


def main_layer(doc, info):
    layers = [layer for layer in doc.descendants()
              if layer.kind in {"pixel", "smartobject"} and layer.is_visible()
              and layer.width > 0 and layer.height > 0]
    path = info.get("main_path") or ""
    for choices in (
        [layer for layer in layers if info.get("transparent") and layer.name.startswith("01_抠图_")],
        [layer for layer in layers if layer.name.startswith(HERO_NAMES)],
        [layer for layer in layers if is_main_path(path) and "/".join(layer_path(layer)) == path],
        [layer for layer in layers if info.get("sku") and layer.name.startswith("商品原大图_")],
        [layer for layer in layers if layer.name.startswith("双击替换_完整模特照片_")],
    ):
        if len(choices) == 1:
            layer = choices[0]
            if layer.has_mask() or layer.has_vector_mask() or layer.clipping:
                raise ValueError("这张底图使用独立蒙版或剪贴层，需先确认固定窗口")
            return layer
        if choices:
            break
    raise ValueError("成品 PSD 中无法唯一确认大图底图")


def component_group(doc, background):
    groups = [layer for layer in doc.descendants()
              if layer.is_group() and layer.name == COMPONENT_GROUP]
    if not groups:
        raise ValueError("这张成品 PSD 缺少「整体组件」组，请用已分组的母版重出这张图")
    if len(groups) != 1:
        raise ValueError("这张成品 PSD 有多个「整体组件」组")
    group = groups[0]
    if background in group.descendants():
        raise ValueError("请把底图大图放在「整体组件」组外")
    if not group.is_visible() or group.width <= 0 or group.height <= 0:
        raise ValueError("「整体组件」组隐藏或没有可见组件")
    return group


def component_masks(group, size):
    """Read mask positions in canvas pixels, including masks on nested groups."""
    masks = {}
    for index, layer in enumerate((group, *group.descendants())):
        if layer.has_mask() and layer.mask.width and layer.mask.height:
            masks[index, layer.name, "像素"] = layer.mask.bbox
        if layer.has_vector_mask():
            masks[index, layer.name, "矢量"] = tuple(
                value * size[axis % 2] for axis, value in enumerate(layer.vector_mask.bbox)
            )
    return masks


def window_bounds(layer, size):
    x0, y0, x1, y1 = 0, 0, *size
    parent = layer.parent
    while parent is not None and parent.kind != "psdimage":
        if parent.has_mask() and not parent.mask.disabled:
            left, top, right, bottom = parent.mask.bbox
            x0, y0, x1, y1 = max(x0, left), max(y0, top), min(x1, right), min(y1, bottom)
        parent = parent.parent
    return x0, y0, x1, y1


def gap_for(bounds, window, previous, dx):
    """Fill only the original photo window. Use off-canvas source pixels first."""
    left, top, right, bottom = bounds
    x0, y0, x1, y1 = window
    x0, x1 = max(x0, left - previous), min(x1, right - previous)
    y0, y1 = max(y0, top), min(y1, bottom)
    if y1 <= y0 or min(right + dx, x1) <= max(left + dx, x0):
        raise ValueError("位移后底图将完全移出窗口，请减少本次位移")
    if left + dx > x0:
        return (x0, y0, left + dx, y1), "left"
    if right + dx < x1:
        return (right + dx, y0, x1, y1), "right"
    return None, None


def edge_pixels(pixels, side, white=False, foreground=None):
    """Stretch calm background colors at the exposed edge, interpolating blocked rows."""
    import numpy as np
    from PIL import Image, ImageFilter

    if side == "right":
        pixels = pixels[:, ::-1]
        if foreground is not None:
            foreground = foreground[:, ::-1]
    width = min(12, pixels.shape[1])
    strip = pixels[:, :width]
    rgb = strip[:, :, :3].astype(np.int16)
    edge = np.median(rgb[:, :min(4, width)], axis=1).astype(np.uint8)
    flat = np.max(np.ptp(rgb, axis=1), axis=1) <= 21
    trusted = flat & (strip[:, :, 3].min(axis=1) >= 205)
    if white:
        trusted &= (rgb.min(axis=(1, 2)) >= 235)
    else:
        # Reject fine strokes and abrupt deviations from the neighboring edge rows.
        smoothed = np.asarray(Image.fromarray(edge[:, None, :]).filter(ImageFilter.MedianFilter(15)))[:, 0]
        trusted &= np.max(np.abs(edge.astype(np.int16) - smoothed.astype(np.int16)), axis=1) <= 17
        if foreground is not None:
            trusted &= ~foreground[:, :width].any(axis=1)
        else:
            # If subject detection is unavailable, only use nearly white background.
            trusted &= (rgb.min(axis=(1, 2)) >= 235)
    rows = np.flatnonzero(trusted)
    if rows.size < max(4, len(edge) // 12):
        if white:
            return np.full((len(edge), 3), 255, dtype=np.uint8)
        raise ValueError("露空侧没有足够可确认的背景边缘，请减小位移")
    positions = np.arange(len(edge))
    return np.column_stack([np.interp(positions, rows, edge[rows, channel])
                            for channel in range(3)]).round().astype(np.uint8)


def ps_call(source, data):
    from ps_com import PSCom

    script = "var J=" + json.dumps(data, ensure_ascii=True) + ";\n" + source
    result = PSCom().run_jsx(script)
    if isinstance(result, dict):
        result = result.get("result") or result.get("error")
    if result != "OK":
        raise RuntimeError(str(result or "Photoshop 未返回结果"))


SUBJECT_JSX = r"""
(function () {
    var doc;
    try {
        doc = app.open(new File(J.input));
        var args = new ActionDescriptor();
        args.putBoolean(stringIDToTypeID('sampleAllLayers'), false);
        executeAction(stringIDToTypeID('autoCutout'), args, DialogModes.NO);
        var b = doc.selection.bounds;
        var f = new File(J.bounds);
        if (!f.open('w')) throw Error('无法写入主体边界');
        f.write([b[0].as('px'), b[1].as('px'), b[2].as('px'), b[3].as('px')].join(','));
        f.close();
        return 'OK';
    } catch (e) { return String(e); }
    finally { if (doc) doc.close(SaveOptions.DONOTSAVECHANGES); }
})();
"""


EDIT_JSX = r"""
(function () {
    var doc, strip;
    var prior = app.documents.length ? app.activeDocument : null;
    function px(n) { return UnitValue(n, 'px'); }
    function layerRef(layer) {
        var ref = new ActionReference();
        ref.putIdentifier(charIDToTypeID('Lyr '), layer.id);
        return ref;
    }
    function setMaskLink(layer, property, linked) {
        var command = new ActionDescriptor(), settings = new ActionDescriptor();
        command.putReference(charIDToTypeID('null'), layerRef(layer));
        settings.putBoolean(property, linked);
        command.putObject(charIDToTypeID('T   '), charIDToTypeID('Lyr '), settings);
        executeAction(charIDToTypeID('setd'), command, DialogModes.NO);
    }
    function linkMasksForMove(layer, changed) {
        var description = executeActionGet(layerRef(layer));
        var properties = ['userMaskLinked', 'vectorMaskLinked'];
        for (var i = 0; i < properties.length; i++) {
            var key = stringIDToTypeID(properties[i]);
            if (description.hasKey(key) && !description.getBoolean(key)) {
                setMaskLink(layer, key, true);
                changed.push({layer: layer, key: key});
            }
        }
        if (layer.typename === 'LayerSet') {
            for (var j = 0; j < layer.layers.length; j++) linkMasksForMove(layer.layers[j], changed);
        }
    }
    try {
        doc = app.open(new File(J.input));
        var parent = doc, layer;
        for (var i = 0; i < J.path.length; i++) {
            layer = null;
            for (var k = 0; k < parent.layers.length; k++) {
                var child = parent.layers[k];
                if (child.name !== J.path[i]) continue;
            if (layer) throw Error('PSD 中有重名的位移图层或组');
                layer = child;
            }
            if (!layer) throw Error('找不到位移图层 ' + J.path[i]);
            if (i < J.path.length - 1) parent = layer;
        }
        doc.activeLayer = layer;
        if (J.mode === 'components') {
            if (layer.typename !== 'LayerSet') throw Error('整体组件须为 PSD 图层组');
            var linked = [];
            linkMasksForMove(layer, linked);
            doc.activeLayer = layer;
            layer.translate(px(J.dx), px(0));
            // 模板替换小图时仍需保持取景窗口，恢复原来的链接状态。
            for (var k = linked.length - 1; k >= 0; k--) {
                setMaskLink(linked[k].layer, linked[k].key, false);
            }
        } else {
            for (var j = parent.layers.length - 1; j >= 0; j--) {
                if (parent.layers[j].name.indexOf(J.prefix) === 0) parent.layers[j].remove();
            }
            layer.translate(px(J.dx), px(0));
            var pad;
            if (J.pad) {
                strip = app.open(new File(J.pad));
                pad = strip.activeLayer.duplicate(doc, ElementPlacement.PLACEATBEGINNING);
                strip.close(SaveOptions.DONOTSAVECHANGES);
                strip = null;
                app.activeDocument = doc;
                pad.move(layer, ElementPlacement.PLACEAFTER);
                var b = pad.bounds;
                pad.translate(px(J.x - b[0].as('px')), px(J.y - b[1].as('px')));
            } else {
                pad = parent.artLayers.add();
                pad.move(layer, ElementPlacement.PLACEAFTER);
                pad.visible = false;
            }
            pad.name = J.prefix + J.total + 'px';
        }
        doc.activeLayer = layer;
        var psdOptions = new PhotoshopSaveOptions();
        psdOptions.layers = true;
        psdOptions.embedColorProfile = true;
        doc.saveAs(new File(J.psd), psdOptions, true, Extension.LOWERCASE);
        var imgOptions;
        if (J.png) {
            imgOptions = new PNGSaveOptions();
        } else {
            imgOptions = new JPEGSaveOptions();
            imgOptions.quality = 12;
            imgOptions.embedColorProfile = true;
        }
        doc.saveAs(new File(J.image), imgOptions, true, Extension.LOWERCASE);
        return 'OK';
    } catch (e) { return String(e); }
    finally {
        if (strip) strip.close(SaveOptions.DONOTSAVECHANGES);
        if (doc) doc.close(SaveOptions.DONOTSAVECHANGES);
        if (prior) app.activeDocument = prior;
    }
})();
"""


def render(info, dx, scratch, mode="base"):
    import numpy as np
    from PIL import Image
    from psd_tools import PSDImage

    psd = Path(info["psd"])
    image = Path(info["image"])
    local_psd = scratch / "input.psd"
    shutil.copy2(psd, local_psd)
    doc = PSDImage.open(local_psd)
    background = main_layer(doc, info)
    layer = background
    previous = 0
    box = None
    strip = None
    if mode == "components":
        layer = component_group(doc, background)
        if layer.right + dx <= 0 or layer.left + dx >= doc.width:
            raise ValueError("位移后整体组件将完全移出画布，请减少本次位移")
    else:
        previous = next((int(other.name[len(PAD_PREFIX):-2]) for other in layer.parent
                         if re.fullmatch(re.escape(PAD_PREFIX) + r"-?\d+px", other.name)), 0)
        box, side = gap_for(layer.bbox, window_bounds(layer, doc.size), previous, dx)
        if info.get("transparent"):
            box = None
    if box:
        pixels = layer.topil().convert("RGBA")
        a = np.asarray(pixels)
        foreground = None
        if not info.get("white"):
            src = scratch / "isolated.png"
            bounds = scratch / "subject.txt"
            pixels.convert("RGB").save(src)
            try:
                ps_call(SUBJECT_JSX, {"input": str(src), "bounds": str(bounds)})
                x0, y0, x1, y1 = [round(float(n)) for n in bounds.read_text().split(",")]
                foreground = np.zeros(a.shape[:2], dtype=bool)
                foreground[max(0, y0-6):y1+6, max(0, x0-6):x1+6] = True
            except (OSError, RuntimeError, ValueError) as exc:
                print("主体边界无法读取，使用纯浅色背景校验：%s" % exc, flush=True)
        colors = edge_pixels(a, side, info.get("white", False), foreground)
        x0, y0, x1, y1 = box
        row = y0 - layer.top
        strip = scratch / "edge.png"
        Image.fromarray(np.repeat(colors[row:row+y1-y0, None, :], x1-x0, axis=1)).save(strip)

    output = scratch / "output"
    output.mkdir()
    new_psd = output / psd.name
    new_image = output / image.name
    ps_call(EDIT_JSX, {"input": str(local_psd), "path": layer_path(layer), "prefix": PAD_PREFIX, "mode": mode,
                      "dx": dx, "total": previous + dx, "pad": str(strip) if strip else "",
                      "x": box[0] if box else 0, "y": box[1] if box else 0,
                      "psd": str(new_psd), "image": str(new_image),
                      "png": image.suffix.lower() == ".png"})
    after = PSDImage.open(new_psd)
    after_background = main_layer(after, info)
    moved = after_background
    if mode == "components":
        moved = component_group(after, after_background)
        if after_background.bbox != background.bbox or layer_path(after_background) != layer_path(background):
            raise ValueError("整体组件位移后底图位置发生变化，成品未覆盖")
        original_masks = component_masks(layer, doc.size)
        moved_masks = component_masks(moved, after.size)
        if original_masks.keys() != moved_masks.keys():
            raise ValueError("整体组件的蒙版结构发生变化，成品未覆盖")
        for key, bounds in original_masks.items():
            expected_mask = tuple(n + dx if i % 2 == 0 else n for i, n in enumerate(bounds))
            if any(abs(a - b) > 0.05 for a, b in zip(expected_mask, moved_masks[key])):
                raise ValueError("「%s」的%s蒙版未随整体组件准确移动，成品未覆盖" % (key[1], key[2]))
    expected = tuple(n + dx if i % 2 == 0 else n for i, n in enumerate(layer.bbox))
    if after.size != doc.size or moved.bbox != expected or layer_path(moved) != layer_path(layer):
        raise ValueError("PSD 回读的位置与预期不符，成品未覆盖")
    with Image.open(new_image) as exported:
        exported.load()
        if exported.size != after.size or (info.get("transparent") and exported.mode != "RGBA"):
            raise ValueError("导出尺寸或透明通道校验失败，成品未覆盖")
    return new_psd, new_image, previous + dx, box, layer.name


def _fingerprint(path):
    return path.stat().st_size, path.stat().st_mtime_ns


def shift(info, dx, backup_root, test_output=None, mode="base"):
    if not isinstance(dx, int) or not 1 <= abs(dx) <= 600:
        raise ValueError("每次位移须为 1–600 像素的整数")
    if mode not in SHIFT_MODES:
        raise ValueError("未知的位移对象")
    paths = [Path(info["psd"]), Path(info["image"])]
    if any(not p.is_file() for p in paths):
        raise ValueError("缺少成品图或同名 PSD")
    original = [_fingerprint(p) for p in paths]
    with tempfile.TemporaryDirectory(prefix="psrun-shift-") as tmp:
        work = Path(tmp)
        psd, image, total, box, name = render(info, dx, work, mode)
        if test_output:
            out = Path(test_output)
            out.mkdir(parents=True, exist_ok=True)
            for p in (psd, image):
                shutil.copy2(p, out / p.name)
        else:
            backup = Path(backup_root) / uuid4().hex
            backup.mkdir(parents=True)
            staged = []
            applied = []
            try:
                if original != [_fingerprint(p) for p in paths]:
                    raise ValueError("渲染期间成品已更新，请重新提交位移")
                for path, result in zip(paths, (psd, image)):
                    shutil.copy2(path, backup / path.name)
                    pending = path.with_name("_shift_" + backup.name + path.suffix)
                    staged.append(pending)
                    shutil.copy2(result, pending)
                for path, pending in zip(paths, staged):
                    os.replace(pending, path)
                    applied.append(path)
            except OSError:
                for path in applied:
                    shutil.copy2(backup / path.name, path)
                raise
            finally:
                for pending in staged:
                    pending.unlink(missing_ok=True)
            print("原件备份 %s" % backup)
    if mode == "components":
        print("%s：%s %+dpx" % (paths[1].name, name, dx))
    else:
        print("%s：%s %+dpx，累计 %+dpx，补边 %s" % (paths[1].name, name, dx, total, box or "无需"))


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ps-bridge" / "src"))
    parser = argparse.ArgumentParser()
    parser.add_argument("info")
    parser.add_argument("dx", type=int)
    parser.add_argument("backup_root")
    parser.add_argument("--test-output")
    parser.add_argument("--mode", choices=SHIFT_MODES, default="base")
    args = parser.parse_args()
    try:
        shift(json.loads(args.info), args.dx, args.backup_root, args.test_output, args.mode)
    except Exception as error:
        sys.exit(str(error))
