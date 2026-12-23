"""All mutable paths and machine integration belong to this checkout."""
import os
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = ROOT / "web"
DATA_DIR = Path(os.environ.get("WORKBUDDY_LISTING_DATA", ROOT / "data")).resolve()
RUNTIME_DIR = Path(os.environ.get("WORKBUDDY_LISTING_RUNTIME", ROOT / "runtime")).resolve()
SCRIPTS_DIR = ROOT / "scripts"
REFERENCES_DIR = ROOT / "references"
AUTOMATION_SCRIPT = ROOT / "automation" / "newflow.mjs"
TOP_AUTOMATION_SCRIPT = ROOT / "automation" / "topflow.mjs"
TOP_CATEGORY_ALIASES = {
    "卫衣": ("卫衣", "卫衣/绒衫", "绒衫", "帽衫"),
    "POLO衫": ("POLO衫", "Polo衫"),
    "T恤": ("T恤", "T恤衫", "长袖T恤", "短袖T恤"),
    "夹克": ("夹克", "夹克/外套"),
    "棉衣": ("棉衣", "棉服", "棉衣/棉服", "棉服/棉衣"),
    "羽绒服": ("羽绒服",),
    "针织衫/毛衣": ("针织衫/毛衣", "毛衣/针织衫", "针织衫/毛衣/羊毛衫",
                 "针织衫", "毛针织衫", "毛衣", "羊毛衫", "羊绒衫"),
    "衬衫": ("衬衫", "衬衣", "男士衬衫", "男士衬衣", "长袖衬衫", "短袖衬衫"),
}
LISTING_CATEGORIES = ("休闲裤", "牛仔裤", *TOP_CATEGORY_ALIASES)
BALENO_CONFIG = ROOT / "private" / "baleno_api.json"
PORT = 8767
HOST = "127.0.0.1"
TASK_PREFIX = "workbuddy-listing-"
ENABLE_WATCHDOG = os.environ.get("LISTING_WORKBENCH_WATCHDOG", "1") == "1"
EGO_BROWSER = os.environ.get("EGO_BROWSER_EXE") or shutil.which("ego-browser") or str(
    Path.home() / ".local" / "share" / "ego" / "active_version_dir" / "ego-browser.exe")
for directory in (DATA_DIR, RUNTIME_DIR):
    directory.mkdir(parents=True, exist_ok=True)


def project_dir(pid):
    """A demand owns its generated files even when another demand has the same style."""
    root = DATA_DIR / "projects" / str(int(pid))
    if root.resolve() != root:
        raise ValueError("需求资料目录不能指向其他目录")
    root.mkdir(parents=True, exist_ok=True)
    return root
