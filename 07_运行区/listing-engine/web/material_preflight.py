"""Check the files the WorkBuddy listing scripts will upload."""
import re
import stat
from collections import defaultdict
from pathlib import Path

import rules


def image_problem(path):
    try:
        info = path.stat()
    except (FileNotFoundError, NotADirectoryError):
        return "未找到"
    except OSError:
        return "无法读取"
    if not stat.S_ISREG(info.st_mode):
        return "不是图片文件"
    return "" if info.st_size > 0 else "空文件"


def detail_number_gaps(paths):
    groups = defaultdict(dict)
    for path in paths:
        match = re.fullmatch(r"(.*?)([0-9]{1,3})", path.stem)
        if not match:
            continue
        prefix, digits = match.groups()
        if prefix and prefix[-1] not in "_- " and not prefix.endswith(("详情", "详情图", "详情页")):
            continue
        groups[prefix][int(digits)] = (digits, path.suffix)

    missing = []
    for prefix, numbers in groups.items():
        lo, hi = min(numbers), max(numbers)
        first = 1 if 1 < lo <= 5 and (prefix.startswith("详情") or prefix.rstrip("_- ").isdigit()) else lo
        if len(numbers) < 2 or hi - first > 50:
            continue
        width = max((len(s) for s, _ in numbers.values() if s.startswith("0")), default=0)
        suffixes = {suffix for _, suffix in numbers.values()}
        suffix = next(iter(suffixes)) if len(suffixes) == 1 else ""
        missing.extend(f"{prefix}{number:0{width}d}{suffix}" for number in range(first, hi)
                       if number not in numbers)
    return missing


def check(source, colors, expected_details=()):
    counts = {"main": 0, "detail": 0, "sku": 0, "sku_expected": len(colors)}
    issues = []

    def response(detail_names=()):
        return {"ok": not issues, "counts": counts, "issues": issues,
                "detail_names": list(detail_names)}

    if not source:
        issues.append({"group": "成品目录", "message": "尚未填写成品目录"})
        return response()

    folder = Path(source)
    try:
        mode = folder.stat().st_mode
    except FileNotFoundError:
        issues.append({"group": "成品目录", "message": f"目录不存在或所在盘未连接（{source}）"})
        return response()
    except OSError:
        issues.append({"group": "成品目录", "message": f"无法读取目录（{source}）"})
        return response()
    if not stat.S_ISDIR(mode):
        issues.append({"group": "成品目录", "message": f"路径不是目录（{source}）"})
        return response()

    def check_files(names, group, count_key):
        for name in names:
            problem = image_problem(folder / name)
            if problem:
                issues.append({"group": group, "message": f"{name} {problem}"})
            else:
                counts[count_key] += 1

    check_files((f"主图{n}.jpg" for n in range(1, 6)), "主图", "main")
    sku_paths = []
    for color in colors:
        if re.search(r'[\\/:*?"<>|\r\n]', color):
            issues.append({"group": "SKU 图", "message": f"颜色「{color}」含不支持的文件名字符"})
        else:
            sku_paths.append(f"{color}.jpg")
    if colors:
        check_files(sku_paths, "SKU 图", "sku")
    else:
        issues.append({"group": "SKU 图", "message": "该款未登记颜色，无法核对 SKU 图"})

    try:
        details = rules.detail_image_files(folder)
    except (FileNotFoundError, NotADirectoryError):
        issues.append({"group": "详情图", "message": "缺少 790 详情图目录"})
        return response()
    except OSError:
        issues.append({"group": "详情图", "message": "无法读取 790 详情图目录"})
        return response()
    if not details:
        issues.append({"group": "详情图", "message": "790 目录没有 JPG、JPEG 或 PNG 详情图"})
    check_files((f"790/{path.name}" for path in details), "详情图", "detail")
    existing = {path.name.casefold() for path in details}
    expected = {}
    for name in (*expected_details, *detail_number_gaps(details)):
        expected.setdefault(name.casefold(), name)
    for key, name in expected.items():
        if key not in existing:
            issues.append({"group": "详情图", "message": f"790/{name} 未找到"})
    return response(path.name for path in details)
