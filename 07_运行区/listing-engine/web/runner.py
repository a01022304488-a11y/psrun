"""Create and stop only tasks owned by this independent workbench."""
import base64
import hashlib
import json
from pathlib import Path
import re
import subprocess
import threading
import time

import config

DETAIL_TEST_PREFIX = "workbuddy-detail-test-"
_START_GUARD = threading.Lock()
_NEXT_START = 0.0


def _quoted(value):
    return "'" + str(value).replace("'", "''") + "'"


def powershell(script, timeout=30):
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    return subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
        capture_output=True, timeout=timeout,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def task_pattern(project_id, *, detail_test=False):
    prefix = DETAIL_TEST_PREFIX if detail_test else config.TASK_PREFIX
    return f"{prefix}{int(project_id)}-*"


def is_running(project_id, *, detail_test=False):
    pattern = task_pattern(project_id, detail_test=detail_test)
    result = powershell(
        "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "
        f"@(Get-ScheduledTask -TaskName {_quoted(pattern)} "
        "-ErrorAction SilentlyContinue | Where-Object { $_.State -eq 'Running' }).Count")
    if result.returncode:
        raise RuntimeError("无法读取当前工作台任务状态")
    return (result.stdout or b"").decode("utf-8-sig", "replace").strip() not in ("", "0")


def prepare(manifest, manifest_path, fill_path=None, size_path=None, *, detail_test=False):
    """Write a reviewable launch plan without registering or starting a task."""
    pid = int(manifest["id"])
    style = re.sub(r"[^A-Za-z0-9_-]", "_", str(manifest["style_no"]))
    key = f"{pid}_{style}"
    manifest_path = Path(manifest_path).resolve()
    job_dir = manifest_path.parent
    wrapper = job_dir / f"_run_{key}.mjs"
    boot_log = job_dir / f"_boot_{key}.log"
    task_name = manifest["task_name"]
    if detail_test:
        script = config.AUTOMATION_SCRIPT.with_name("detail_test.mjs").resolve()
        prefix, record = DETAIL_TEST_PREFIX, f"detail-test-{pid}.json"
    else:
        script = (config.TOP_AUTOMATION_SCRIPT if manifest.get("category") in config.TOP_CATEGORY_ALIASES
                  else config.AUTOMATION_SCRIPT).resolve()
        prefix, record = config.TASK_PREFIX, f"job-{pid}.json"
    if (not str(task_name).startswith(f"{prefix}{pid}-") or job_dir.name != task_name or
            not job_dir.is_relative_to(config.RUNTIME_DIR.resolve()) or Path(manifest["log"]).resolve().parent != job_dir):
        raise ValueError("Task name does not belong to this workbench/project")
    if not script.is_file():
        raise FileNotFoundError(script)
    # Distinct imports isolate simultaneous runs without mutating a shared Node environment.
    launch = {"id": pid, "task": task_name, "detailTest": detail_test, "manifest": str(manifest_path),
              "digest": hashlib.sha256(manifest_path.read_bytes()).hexdigest()}
    if not detail_test:
        for field, value in (("fill", fill_path), ("size", size_path)):
            if not value or Path(value).resolve().parent != job_dir:
                raise ValueError("任务资料路径与当前批次不一致")
            launch[field] = str(Path(value).resolve())
    lines = ['import { appendFileSync } from "node:fs";',
             f"const LOG = {json.dumps(str(boot_log))};",
             f"const entry = new URL({json.dumps(script.as_uri())});",
             f'entry.searchParams.set("job", JSON.stringify({json.dumps(launch)}));']
    lines.extend(["try {", "  await import(entry.href);", "} catch (e) {",
                  '  appendFileSync(LOG, "BOOT FAIL " + (e?.stack || e) + "\\n");',
                  "  process.exitCode = 1;", "}"])
    wrapper.write_text("\n".join(lines) + "\n", encoding="utf-8")
    # Percent-encoded file URLs keep the command line ASCII even in Chinese paths.
    arguments = f'''nodejs -e "await import('{wrapper.as_uri()}')"'''
    ps_script = (
        "$ErrorActionPreference = 'Stop'\n"
        f"$action = New-ScheduledTaskAction -Execute {_quoted(config.EGO_BROWSER)} "
        f"-Argument {_quoted(arguments)}\n"
        "$principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME "
        "-LogonType Interactive -RunLevel Limited\n"
        f"Register-ScheduledTask -TaskName {_quoted(task_name)} -Action $action "
        "-Principal $principal -Force | Out-Null\n"
        f"Start-ScheduledTask -TaskName {_quoted(task_name)}\n")
    ps_file = job_dir / f"_launch_{key}.ps1"
    ps_file.write_text(ps_script, encoding="utf-8-sig")
    plan = {"project_id": pid, "queue_id": manifest.get("queue_id"), "task": task_name, "script": str(script),
            "manifest": str(manifest_path), "wrapper": str(wrapper), "wrapper_uri": wrapper.as_uri(),
            "boot_log": str(boot_log), "log": manifest["log"], "powershell": str(ps_file),
            "arguments": arguments}
    (config.RUNTIME_DIR / record).write_text(
        json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    return plan


def start(plan):
    global _NEXT_START
    for filename in (plan["boot_log"], plan["log"]):
        Path(filename).write_text("", encoding="utf-8")
    script = Path(plan["powershell"]).read_text(encoding="utf-8-sig")
    # Stagger browser startup only. Windows runs the two jobs independently after dispatch.
    with _START_GUARD:
        delay = _NEXT_START - time.monotonic()
        if delay > 0:
            time.sleep(delay)
        try:
            result = powershell(script, timeout=90)
        finally:
            _NEXT_START = time.monotonic() + 2
    if result.returncode:
        raise RuntimeError((result.stderr or b"").decode("utf-8", "replace")[:600])


def stop(project_id):
    """Snapshot descendants of our exact wrapper, then stop only that task tree."""
    record = config.RUNTIME_DIR / f"job-{int(project_id)}.json"
    if not record.exists():
        return  # Never stop a job inherited from the source database.
    plan = json.loads(record.read_text(encoding="utf-8"))
    wrapper = Path(plan["wrapper"]).resolve()
    if not wrapper.is_relative_to(config.RUNTIME_DIR.resolve()):
        raise ValueError("Job wrapper is outside this checkout")
    marker = _quoted(wrapper.as_uri())
    pattern = _quoted(task_pattern(project_id))
    script = (
        "$all = @(Get-CimInstance Win32_Process)\n"
        f"$roots = @($all | Where-Object {{ $_.CommandLine -and $_.CommandLine.Contains({marker}) }})\n"
        "$ids = [System.Collections.Generic.HashSet[int]]::new()\n"
        "$pending = [System.Collections.Generic.Queue[int]]::new()\n"
        "foreach ($root in $roots) { $pending.Enqueue([int]$root.ProcessId) }\n"
        "while ($pending.Count) { $current = $pending.Dequeue(); "
        "if ($ids.Add($current)) { foreach ($child in $all) { "
        "if ([int]$child.ParentProcessId -eq $current) { $pending.Enqueue([int]$child.ProcessId) } } } }\n"
        f"Get-ScheduledTask -TaskName {pattern} -ErrorAction SilentlyContinue | "
        "Stop-ScheduledTask -ErrorAction SilentlyContinue\n"
        "foreach ($ownedId in $ids) { Stop-Process -Id $ownedId -Force -ErrorAction SilentlyContinue }\n")
    result = powershell(script)
    if result.returncode:
        raise RuntimeError("停止当前工作台任务失败")
