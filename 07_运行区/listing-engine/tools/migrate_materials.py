"""One-time copy of legacy flat workbooks. Originals and historical jobs are read only."""
from collections import Counter
from pathlib import Path
import argparse
import hashlib
import json
import shutil
import sqlite3
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web"))
import config


BOOKS = {"xlsx":"价格库存商品编码表", "spec_xlsx":"商品规格",
         "size_xlsx":"尺码表", "base_xlsx":"基础信息表"}


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def snapshot(pid, project, stem):
    runtime = config.RUNTIME_DIR
    plan = read(runtime / f"job-{pid}.json")
    folder = (runtime / "jobs" / plan["task"]).resolve()
    if (plan["project_id"] != pid or folder.parent != runtime / "jobs" or
            not folder.name.startswith(f"{config.TASK_PREFIX}{pid}-")):
        raise ValueError(f"#{pid} 历史任务不属于该需求")
    man = read(folder / f"{stem}-manifest.json")
    bound = man["binding"]
    if (man["id"] != pid or man["task_name"] != folder.name or bound["project_id"] != pid or
            bound["stem"] != stem or bound["item_no"] != f"{project['pref']}-{project['style_no']}" or
            Path(man["src"]) != Path(project["path_norm"])):
        raise ValueError(f"#{pid} 历史任务与登记不匹配")
    for kind, label in BOOKS.items():
        record = bound["inputs"][kind]
        file = folder / f"{stem}-{label}.xlsx"
        if (file.name != record["file"] or file.resolve().parent != folder or
                hashlib.sha256(file.read_bytes()).hexdigest() != record["sha256"]):
            raise ValueError(f"#{pid} 历史表格校验不通过")
    return folder, man


def migrate(apply=False):
    base = config.DATA_DIR.resolve()
    target = base / "projects"
    if target.exists() or target.is_symlink():
        raise FileExistsError("需求资料目录已存在，不覆盖已有文件")
    db = sqlite3.connect((base / "hub.db").as_uri() + "?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    try:
        projects = list(db.execute("SELECT id,stall,style_no,pref,path_norm FROM project"))
        if (db.execute("SELECT 1 FROM project WHERE gen_status='生成中' OR status='上架中'").fetchone() or
                db.execute("SELECT 1 FROM listing_queue WHERE state IN ('queued','launching','running')").fetchone()):
            raise RuntimeError("有任务正在运行或排队，未迁移")
    finally:
        db.close()
    counts = Counter(f"{p['stall']}-{p['style_no']}".casefold() for p in projects)
    with tempfile.TemporaryDirectory(dir=base, prefix=".migrate-") as temp:
        staging = Path(temp) / "projects"
        staging.mkdir()
        for p in projects:
            pid = p["id"]
            stem = f"{p['stall']}-{p['style_no']}"
            if Path(stem).name != stem:
                raise ValueError(f"#{pid} 档口款号路径无效")
            dest = staging / str(pid)
            dest.mkdir()
            filename = f"{stem}-manifest.json"
            man = read(base / filename) if (base / filename).is_file() else {}
            src = base
            if (man and (man.get("id") != pid or Path(man.get("src","")) != Path(p["path_norm"]))) or (
                    not man and counts[stem.casefold()] > 1):
                src, man = snapshot(pid, p, stem)
                print(f"#{pid} {stem} using verified historical workbooks")
            files = [f"{stem}-{label}.xlsx" for label in BOOKS.values()]
            if src == base:
                files.extend(f"{stem}-{suffix}" for suffix in ("AI识图表.xlsx","文字信息表.xlsx","llm.json"))
            for name in files:
                file = src / name
                if file.is_file() and file.resolve().parent == src:
                    shutil.copyfile(file, dest / name)
            if man:
                directory = target / str(pid)
                for key, label in BOOKS.items():
                    man[key] = str(directory / f"{stem}-{label}.xlsx")
                for key in ("binding", "queue_id", "resume_materials", "previous_listing"):
                    man.pop(key, None)
                man.update(out_dir=str(directory), log=str(directory / "run.log"))
                (dest / filename).write_text(json.dumps(man, ensure_ascii=False, indent=2), encoding="utf-8")
        print("projects", len(projects), "workbooks", len(list(staging.glob("*/*.xlsx"))))
        if apply:
            if staging.resolve().parent.parent != base or target.resolve() != target or target.exists():
                raise RuntimeError("目标目录已改变")
            staging.rename(target)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    migrate(parser.parse_args().apply)
