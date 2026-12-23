# -*- coding: utf-8 -*-
"""成品图片备份 / 还原（2026-11-27 厅长拍板：只备份图片；2026-12-08 改为 PSD 也备份）。

## 为什么

11-26 17:29 输出目录被清空，多套成品（jpg + psd）直接消失，只能整套重出。
重出要开 PS、每套 3–5 分钟，而且算法改过之后结果不一定和上一版一致。

## 口径（厅长 2026-11-27 → 2026-12-08 修订）

| 项 | 值 |
|---|---|
| 备份内容 | `*.jpg` 一版 + `*.psd` 一版（都不含 `790/` 详情页） |
| jpg 落点 | `<07_运行区>/_成品备份/<档口>/<款号>/<YYYYmmdd-HHMMSS>/`，保留 `backup.keep` 版（默认 3） |
| psd 落点 | `<07_运行区>/_成品备份_psd/<档口>/<款号>/<YYYYmmdd-HHMMSS>/`，保留 `backup.keep_psd` 版（默认 1） |
| 开关 | `backup.enabled` 总开关；`backup.include_psd` 单独控制 PSD（默认开） |
| 触发 | 整套 `--run` 且验收通过后（与 E222 中间件清理同一处） |
| 失败 | 只打印告警，不阻断出图 |

psd 单张 ~100 MB，一套 19 张 ≈ 2 GB —— 所以 PSD 默认只留 1 版（`backup.keep_psd`），
jpg 仍留 3 版（≈ 100 MB 以内）。要更省把 `backup.keep_psd` 设 0（= 不裁剪）或关 `include_psd`。

## 还原

`restore(plan, ts)`：先把**当前**成品再备份一版（防止还原错了没退路），
再把指定版本的 jpg 复制回成品目录。只覆盖 jpg，不碰 psd / 790 / _问题汇总.md
（PSD 需要时从 `_成品备份_psd/` 人工拷回，避免一次还原 2 GB）。
"""

import glob
import os
import shutil
import time

RUN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # 07_运行区
ROOT = os.path.join(RUN, "_成品备份")
ROOT_PSD = os.path.join(RUN, "_成品备份_psd")


def _cfg_int(key, default):
    try:
        import appconfig
        return int(appconfig.get(key, default))
    except Exception:  # noqa: BLE001
        return default


def _enabled():
    try:
        import appconfig
        return bool(appconfig.get("backup.enabled", True))
    except Exception:  # noqa: BLE001
        return True


def _include_psd():
    """2026-12-08 厅长：PSD 也要备份（默认开）。"""
    try:
        import appconfig
        return bool(appconfig.get("backup.include_psd", True))
    except Exception:  # noqa: BLE001
        return True


def _store_style(plan):
    """从 plan 取档口 / 款号；plan 缺字段时从 out 路径倒数两级兜底。"""
    plan = plan or {}
    store = str(plan.get("store") or "").strip()
    style = str(plan.get("style") or "").strip()
    out = str(plan.get("out") or "").replace("\\", "/").rstrip("/")
    if out:
        parts = out.split("/")
        if not style and parts:
            style = parts[-1]
        if not store and len(parts) >= 2:
            store = parts[-2]
    return (store or "未分档口"), style


def _version_dir(plan, ts=None):
    store, style = _store_style(plan)
    if not style:
        return ""
    ts = ts or time.strftime("%Y%m%d-%H%M%S")
    return os.path.join(ROOT, store, style, ts)


def list_versions(plan):
    """返回该款已有备份版本，新的在前。"""
    store, style = _store_style(plan)
    if not style:
        return []
    base = os.path.join(ROOT, store, style)
    if not os.path.isdir(base):
        return []
    out = []
    for name in sorted(os.listdir(base), reverse=True):
        d = os.path.join(base, name)
        if not os.path.isdir(d):
            continue
        files = sorted(glob.glob(os.path.join(d, "*.jpg")))
        if not files:
            continue
        out.append({
            "ts": name,
            "dir": d,
            "count": len(files),
            "bytes": sum(os.path.getsize(f) for f in files),
            "mtime": time.strftime("%Y-%m-%d %H:%M:%S",
                                   time.localtime(os.path.getmtime(d))),
            "sample": [os.path.basename(f) for f in files[:3]],
        })
    return out


def backup(plan, keep=None, verbose=True):
    """把成品目录下的 jpg 备份一版。返回 (文件数, 字节数, 目标目录)。"""
    if not _enabled():
        return (0, 0, "")
    out = str((plan or {}).get("out") or "")
    if not out or not os.path.isdir(out):
        return (0, 0, "")
    files = sorted(glob.glob(os.path.join(out, "*.jpg")))      # 非递归：不含 790/
    if not files:
        return (0, 0, "")
    store, style = _store_style(plan)
    if not style:
        return (0, 0, "")
    ts = time.strftime("%Y%m%d-%H%M%S")
    dest = os.path.join(ROOT, store, style, ts)
    n, size = 0, 0
    try:
        os.makedirs(dest, exist_ok=True)
        for f in files:
            try:
                shutil.copy2(f, os.path.join(dest, os.path.basename(f)))
                n += 1
                size += os.path.getsize(f)
            except OSError as exc:
                if verbose:
                    print("   ! 备份跳过 %s：%s" % (os.path.basename(f), str(exc)[:40]))
    except OSError as exc:
        if verbose:
            print("   ! 成品备份失败（不影响出图）：%s" % str(exc)[:80])
        return (0, 0, "")
    # 只留最近 keep 版
    keep = _cfg_int("backup.keep", 3) if keep is None else int(keep)
    try:
        base = os.path.join(ROOT, store, style)
        olds = [d for d in sorted(os.listdir(base)) if os.path.isdir(os.path.join(base, d))]
        for name in olds[:-keep] if keep > 0 else []:
            shutil.rmtree(os.path.join(base, name), ignore_errors=True)
    except OSError:
        pass
    if verbose:
        print("   💾 成品备份：%d 张 / %.1f MB → %s" % (n, size / 1048576.0, dest))

    # —— PSD 备份（2026-12-08 厅长：所有 PSD 都要保存，备份也不能只备 jpg）——
    if _include_psd():
        psds = sorted(glob.glob(os.path.join(out, "*.psd")))     # 非递归：不含 790/
        if psds:
            pdest = os.path.join(ROOT_PSD, store, style, ts)
            pn = psize = 0
            try:
                os.makedirs(pdest, exist_ok=True)
                for f in psds:
                    try:
                        shutil.copy2(f, os.path.join(pdest, os.path.basename(f)))
                        pn += 1
                        psize += os.path.getsize(f)
                    except OSError as exc:
                        if verbose:
                            print("   ! PSD 备份跳过 %s：%s" % (os.path.basename(f), str(exc)[:40]))
                kp = _cfg_int("backup.keep_psd", 1)
                if kp > 0:
                    pbase = os.path.join(ROOT_PSD, store, style)
                    polds = [d for d in sorted(os.listdir(pbase))
                             if os.path.isdir(os.path.join(pbase, d))]
                    for name in polds[:-kp]:
                        shutil.rmtree(os.path.join(pbase, name), ignore_errors=True)
                if verbose:
                    print("   💾 PSD 备份：%d 个 / %.1f MB → %s" % (pn, psize / 1048576.0, pdest))
            except OSError as exc:
                if verbose:
                    print("   ! PSD 备份失败（不影响出图）：%s" % str(exc)[:80])
    return (n, size, dest)


def restore(plan, ts, verbose=True):
    """把某个备份版本还原回成品目录。返回 (还原文件数, 目标目录, 还原前备份目录)。"""
    versions = {v["ts"]: v for v in list_versions(plan)}
    if ts not in versions:
        raise ValueError("找不到备份版本 %s（现有：%s）"
                         % (ts, "、".join(list(versions)[:5]) or "无"))
    out = str((plan or {}).get("out") or "")
    if not out:
        raise ValueError("plan 里没有成品目录")
    os.makedirs(out, exist_ok=True)
    # 先把当前成品备份一版，避免还原错了没退路
    _, _, pre = backup(plan, verbose=verbose)
    n = 0
    for f in sorted(glob.glob(os.path.join(versions[ts]["dir"], "*.jpg"))):
        try:
            dst = os.path.join(out, os.path.basename(f))
            shutil.copy2(f, dst)
            os.utime(dst, None)
            n += 1
        except OSError as exc:
            if verbose:
                print("   ! 还原跳过 %s：%s" % (os.path.basename(f), str(exc)[:40]))
    return (n, out, pre)
