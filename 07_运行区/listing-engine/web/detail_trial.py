"""The opt-in image trial has its own task and never enters the publishing queue."""
from datetime import datetime
import json
from pathlib import Path
import threading
import time

import config
import runner

START_LOCK = threading.Lock()


def status(pid):
    record = config.RUNTIME_DIR / f"detail-test-{pid}.json"
    if not record.is_file():
        return {"active": False, "lines": []}
    plan = json.loads(record.read_text(encoding="utf-8"))
    name = plan["task"]
    folder = config.RUNTIME_DIR / "detail-tests" / name
    log, boot = (Path(plan[k]).resolve() for k in ("log", "boot_log"))
    if (plan["project_id"] != pid or not name.startswith(f"{runner.DETAIL_TEST_PREFIX}{pid}-")
            or Path(name).name != name or log != folder / "run.log" or boot.parent != folder
            or not boot.name.startswith(f"_boot_{pid}_") or boot.suffix != ".log"):
        raise ValueError("详情上传测试记录不属于当前需求")
    lines = log.read_text(encoding="utf-8", errors="replace").splitlines() if log.is_file() else []
    terminal_markers = ("详情上传测试结束", "详情批传测试结束", "测试中断")
    terminal = any(marker in line for line in lines for marker in terminal_markers)
    if not terminal and boot.is_file():
        reason = boot.read_text(encoding="utf-8", errors="replace").splitlines()
        if reason:
            lines.append("测试中断 · " + reason[0].removeprefix("BOOT FAIL ")[:300])
            terminal = True
    if not terminal and time.time() - max(record.stat().st_mtime, log.stat().st_mtime if log.exists() else 0) > 40:
        if not runner.is_running(pid, detail_test=True):
            lines.append("测试进程已退出，未取得完整结果")
            terminal = True
    return {"active":not terminal, "lines":lines}


def start(project, profile, count):
    pid = project["id"]
    root = Path(project["path_norm"])
    if any(not (root / f"主图{n}.jpg").is_file() for n in range(1, 6)):
        raise ValueError("请检查主图1.jpg 至主图5.jpg 是否齐全")
    actual = sum(1 for item in (root / "790").iterdir()
                 if item.is_file() and item.suffix.lower() in (".jpg", ".jpeg", ".png"))
    if not actual or actual != count:
        raise ValueError("详情图为空或数量已变化，请刷新后核对")
    if status(pid)["active"] or runner.is_running(pid, detail_test=True):
        raise ValueError("本款已有详情上传测试，请先查看测试日志")
    name = f"{runner.DETAIL_TEST_PREFIX}{pid}-{datetime.now():%Y%m%d%H%M%S%f}"
    folder = config.RUNTIME_DIR / "detail-tests" / name
    manifest = {key:project[key] for key in ("id", "stall", "style_no")}
    manifest.update(task_name=name, profile=profile, src=str(root), count=actual, log=str(folder / "run.log"))
    filename = f"{project['stall']}-{project['style_no']}-manifest.json"
    if Path(filename).name != filename:
        raise ValueError("档口名或款号含有路径分隔符")
    folder.mkdir(parents=True, exist_ok=False)
    path = folder / filename
    path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    plan = runner.prepare(manifest, path, detail_test=True)
    try:
        runner.start(plan)
    except Exception:
        Path(plan["boot_log"]).write_text("无法启动详情上传测试，请检查浏览器和计划任务", encoding="utf-8")
        raise
