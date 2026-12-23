# -*- coding: utf-8 -*-
"""cutout_rembg.py —— 白底转透明，用 rembg（u2net/isnet/birefnet）替代 PIL 连通白算法。

为什么换（2026-10-30 用户：「白底图扣的不是很好」）：
  PIL 版「从四边连通扫描白」会把**压在衣服内侧的白色高光/褶皱亮边**留在 alpha 里，
  导出后就是一圈白边；rembg 是语义分割，边缘是抗锯齿的软过渡，白边残留 ≈ 0。

用法（跑在 rembg 专用 venv：D:/psrun/07_运行区/rembg_env/Scripts/python.exe）：
  cutout_rembg.py <src.jpg> <out_800.png> [model]
产物：800×800 RGBA（整图 contain 居中，与 E109 的交付口径一致）。

退出码：0 成功；2 参数错；3 rembg 不可用（调用方应回落到 PIL 算法）。
"""
import sys
import time

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

W = H = 800


def main():
    if len(sys.argv) < 3:
        print(__doc__)
        return 2
    src, out = sys.argv[1], sys.argv[2]
    model = sys.argv[3] if len(sys.argv) > 3 else "u2net"
    # --full：输出原图尺寸（不缩放）；--size N：指定长边（默认 800 contain）
    full = "--full" in sys.argv
    size = W
    if "--size" in sys.argv:
        size = int(sys.argv[sys.argv.index("--size") + 1])
    try:
        from PIL import Image
        from rembg import new_session
    except Exception as exc:  # noqa: BLE001
        print("rembg 不可用：%s" % exc)
        return 3

    im = Image.open(src).convert("RGB")
    # --gpu / --dml：显式指定加速 provider（本机无 CUDA toolkit，走 DirectML）
    _kw = {}
    if "--dml" in sys.argv:
        _kw["providers"] = ["DmlExecutionProvider", "CPUExecutionProvider"]
    elif "--gpu" in sys.argv:
        _kw["providers"] = ["CUDAExecutionProvider", "CPUExecutionProvider"]
    _ts = time.time()
    try:
        sess = new_session(model, **_kw)
    except Exception as exc:  # noqa: BLE001
        # 2026-12-03：指定 provider（--dml / --gpu）不可用时不许整步失败 → 回落 CPU 重建
        if _kw:
            print("   ! provider %s 不可用（%s）→ 回落到 CPU"
                  % (_kw.get("providers"), str(exc)[:80]))
        sess = new_session(model)
    if "--verbose" in sys.argv:
        import onnxruntime as _ort
        print("   session %.1fs providers=%s"
              % (time.time() - _ts, _ort.get_session_providers(sess.inner_session)
                 if hasattr(_ort, "get_session_providers") else
                 sess.inner_session.get_providers()))
    _t0 = time.time()
    # BiRefNet 是**动态分辨率**模型：直接喂 5360² 会在 CPU 上跑到几十分钟。
    # 统一策略：推理侧长边封顶到 infer_max（默认 1600），再把 mask 放大回原尺寸
    # → 原图输出的 RGB 仍是原始像素（只放大 mask），不会被缩小。
    infer_max = 1600
    if "--infer-max" in sys.argv:
        infer_max = int(sys.argv[sys.argv.index("--infer-max") + 1])
    long_side = max(im.size)
    if long_side > infer_max:
        k0 = infer_max / float(long_side)
        small = im.resize((max(1, int(round(im.width * k0))), max(1, int(round(im.height * k0)))),
                          Image.LANCZOS)
    else:
        small = im
    mask = sess.predict(small)[0]
    if mask.size != im.size:
        mask = mask.resize(im.size, Image.LANCZOS)
    cut = im.copy()
    cut.putalpha(mask)                                  # RGBA，RGBA 的 RGB = 原始像素
    if "--verbose" in sys.argv:
        print("   推理 %dx%d → mask 回原尺寸 %dx%d（%.1fs）"
              % (small.width, small.height, im.width, im.height, time.time() - _t0))
    # 白底去色污染（decontamination）：半透明边缘像素的 RGB 里混着白底，
    # 直接放到深色背景上会显出一圈浅色毛边。按 alpha 反解前景色：
    #   F = (C − (1−α)·255) / α
    if "--no-decontam" not in sys.argv:
        import numpy as np
        a = np.asarray(cut).astype(np.float32)
        al = (a[..., 3:4] / 255.0)
        bg = 255.0
        fg = (a[..., :3] - (1.0 - al) * bg) / np.clip(al, 1e-3, 1.0)
        a[..., :3] = np.clip(fg, 0, 255)
        cut = Image.fromarray(a.astype(np.uint8), "RGBA")
    # --also-full <path>：同一次推理再落一份原图尺寸的透明图（不用跑两遍）
    # 放在去色污染之后，保证两版颜色处理一致
    if "--also-full" in sys.argv:
        _fp = sys.argv[sys.argv.index("--also-full") + 1]
        cut.save(_fp)
        import numpy as np
        _al = np.asarray(cut)[..., 3]
        print("OK %s  %dx%d（原图尺寸，不缩放）  rembg/%s 保留 %.1f%% 不透明"
              % (_fp, cut.width, cut.height, model, float((_al > 8).mean()) * 100))
    if full:
        cut.save(out)
        import numpy as np
        al = np.asarray(cut)[..., 3]
        print("OK %s  %dx%d（原图尺寸，不缩放）  rembg/%s 保留 %.1f%% 不透明"
              % (out, cut.width, cut.height, model, float((al > 8).mean()) * 100))
        return 0
    k = min(size / float(cut.width), size / float(cut.height))
    nw, nh = int(round(cut.width * k)), int(round(cut.height * k))
    cut = cut.resize((nw, nh), Image.LANCZOS)
    canvas = Image.new("RGBA", (size, size), (255, 255, 255, 0))
    canvas.paste(cut, ((size - nw) // 2, (size - nh) // 2), cut)
    canvas.save(out)

    import numpy as np
    al = np.asarray(canvas)[..., 3]
    print("OK %s  %dx%d  rembg/%s 保留 %.1f%% 不透明（原图 %dx%d）"
          % (out, size, size, model, float((al > 8).mean()) * 100, im.width, im.height))
    return 0


if __name__ == "__main__":
    sys.exit(main())
