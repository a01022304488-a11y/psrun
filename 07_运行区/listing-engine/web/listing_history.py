"""Read only the selected demand's saved runs. A client never supplies a file path."""
from datetime import datetime
import json
from pathlib import Path
import re

import config


def _json(file):
    try:
        item = json.loads(file.read_text(encoding="utf-8-sig"))
        return item if isinstance(item, dict) else {}
    except (OSError, ValueError):
        return {}


def _records(pid):
    root = config.RUNTIME_DIR.resolve()
    jobs = root / "jobs"
    prefix = f"{config.TASK_PREFIX}{pid}-"
    for folder in jobs.glob(prefix + "*") if jobs.resolve() == jobs else ():
        if folder.resolve() != folder or not folder.is_dir():
            continue
        try:
            when = datetime.strptime(folder.name.rsplit("-", 1)[-1], "%Y%m%d%H%M%S%f")
        except ValueError:
            continue
        manifests = list(folder.glob("*-manifest.json"))
        if len(manifests) != 1 or manifests[0].resolve().parent != folder:
            continue
        info = _json(manifests[0])
        if info.get("id") != pid or info.get("task_name") != folder.name:
            continue
        style = re.sub(r"[^A-Za-z0-9_-]", "_", str(info.get("style_no", "")))
        log, boot = folder / "run.log", folder / f"_boot_{pid}_{style}.log"
        if log.resolve() != log or boot.resolve() != boot or not (log.is_file() or boot.is_file()):
            continue
        yield when, folder.name, log, boot, info.get("queue_id")

    # Early versions saved a shared style log. Require the demand's explicit plan.
    plan = _json(root / f"job-{pid}.json")
    if plan.get("project_id") == pid and str(plan.get("task", "")).startswith(prefix):
        log, boot = (Path(plan.get(key) or ".").resolve() for key in ("log", "boot_log"))
        if (log.parent == config.DATA_DIR and log.name.endswith("-run.log") and log.is_file()
                and boot.parent == root and boot.name.startswith(f"_boot_{pid}_") and boot.suffix == ".log"):
            yield datetime.fromtimestamp(log.stat().st_mtime), "legacy", log, boot, None


def get_logs(project, queue, run, failure_for, progress_for):
    pid = project["id"]
    state = queue.get("state")
    pending = state in ("queued", "launching")
    running = state == "running" or project["status"] == "上架中"
    status = {"queued":"排队中", "launching":"启动中", "running":"上架中",
              "failed":"上架失败", "canceled":"已取消", "review":"发布待核对"}.get(state, project["status"])
    result = dict(ok=True, project_id=pid, stall=project["stall"], style_no=project["style_no"],
                  active=pending or running, status=status, selected="", runs=[], lines=[],
                  progress={"pct":0, "stage":status}, error=queue.get("message") or "")
    for index, (when, key, log, boot, queue_id) in enumerate(sorted(_records(pid), reverse=True)):
        current = index == 0 and not pending and (not queue or not queue_id or queue_id == queue.get("id"))
        try:
            lines = log.read_text(encoding="utf-8-sig", errors="replace").splitlines() if log.is_file() else []
            error = failure_for(lines, boot)
        except OSError:
            lines, error = [], "暂时无法读取该次日志"
        confirmed = any("PUBLISH_CONFIRMED " in line for line in lines)
        submitted = any("准备点击发布商品" in line or "已点击发布商品" in line for line in lines)
        if current and state in ("failed", "canceled") and not queue_id and confirmed:
            current = False
        if current and queue.get("message") and not error:
            error = queue["message"]
        label = ("已发布（下架）" if confirmed else "上架中" if current and running and not error
                 else "发布待核对" if submitted else "已取消" if current and state == "canceled"
                 else "中断" if error else "未完成")
        result["runs"].append({"id":key, "label":f"{when:%Y-%m-%d %H:%M:%S} · {label}"})
        if key == run or (not run and current):
            result.update(selected=key, lines=lines, status=label, error=error,
                          progress=progress_for(project, lines=lines, boot=boot))
    if run and not result["selected"]:
        raise LookupError
    return result
