# -*- coding: utf-8 -*-
"""git_release.py —— 一键「提交 + 打版本标签 + 推送」（每次更新 = 一个版本）。

用法（任意目录执行，自动定位仓库根）：
    python 06_工具/git_release.py "更新说明"
    python 06_工具/git_release.py "更新说明" --no-push
    python 06_工具/git_release.py "更新说明" --force      # 跳过安全闸（慎用）

版本号：
    当天第 1 个版本  vYYYY.MM.DD
    同一天后续版本    vYYYY.MM.DD-2、vYYYY.MM.DD-3 …
    例：v2026.12.23 / v2026.12.23-2 / v2026.12.23-3

流程：
    1. git add -A（资产/备份/缓存已由 .gitignore 挡住）
    2. 安全闸：staged 文件 > 10MB、命中 .env/.db/.psd/.venv/node_modules、疑似密钥 → 中止
    3. git commit -m "<更新说明>"
    4. 打标签（版本号自动取下一个）
    5. 推送分支 + 标签（优先直连；直连失败回退环境变量 HTTPS_PROXY；每个通道重试 3 次）
"""
from __future__ import annotations

import argparse
import datetime
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAX_MB = 10
BANNED = re.compile(r'(^|/)(\.env|.*\.(db|sqlite|psd|psb))$|(^|/)(\.venv|node_modules)/', re.I)
SECRET = re.compile(
    r'(BASE_TOKEN|app_secret|api[_-]?key|password|secret|token)\s*[=:]\s*["\'][A-Za-z0-9_\-]{12,}',
    re.I,
)


def _fix_stdout():
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
        sys.stderr.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass


def git(args, check=True, text=True):
    p = subprocess.run(
        ['git'] + args, cwd=ROOT, capture_output=True, text=True, encoding='utf-8', errors='replace'
    )
    if check and p.returncode != 0:
        sys.stderr.write((p.stdout or '') + (p.stderr or ''))
        raise SystemExit('命令失败: git ' + ' '.join(args))
    return p.stdout.strip() if text else p.stdout


def proxy_args():
    """直连参数：显式清空代理。本机环境代理经常握手失败，直连反而通。"""
    return ['-c', 'http.proxy=']


def env_proxy_args():
    """回退通道：环境里有 HTTPS_PROXY 时用它（只用于本次命令，不写进 git config）。"""
    px = os.environ.get('HTTPS_PROXY') or os.environ.get('https_proxy')
    return ['-c', f'http.proxy={px}'] if px else []


def next_version():
    base = 'v' + datetime.date.today().strftime('%Y.%m.%d')
    tags = set(git(['tag', '-l']).splitlines())
    if base not in tags:
        return base
    n = 2
    while f'{base}-{n}' in tags:
        n += 1
    return f'{base}-{n}'


def staged_files():
    out = git(['-c', 'core.quotepath=false', 'diff', '--cached', '--name-only'])
    return [x for x in out.splitlines() if x.strip()]


def security_gate():
    bad = []
    for f in staged_files():
        if BANNED.search(f):
            bad.append(f'禁止入库文件: {f}')
            continue
        p = os.path.join(ROOT, f)
        if os.path.isfile(p) and os.path.getsize(p) > MAX_MB * 1024 * 1024:
            bad.append(f'超过 {MAX_MB}MB: {f} ({os.path.getsize(p) / 1048576:.1f} MB)')
    diff = git(['diff', '--cached', '-U0'])
    for line in diff.splitlines():
        if line.startswith('+') and not line.startswith('+++') and SECRET.search(line):
            bad.append('疑似密钥/口令: ' + line[:100])
    return bad


def push_retry(extra, attempts=3):
    variants = [proxy_args()]
    fallback = env_proxy_args()
    if fallback:
        variants.append(fallback)
    last = ''
    for vi, v in enumerate(variants):
        tag = '直连' if vi == 0 else '代理'
        for i in range(1, attempts + 1):
            p = subprocess.run(
                ['git'] + v + ['push'] + extra,
                cwd=ROOT, capture_output=True, text=True, encoding='utf-8', errors='replace',
            )
            if p.returncode == 0:
                return True, (p.stdout or '') + (p.stderr or '')
            last = (p.stderr or p.stdout or '').strip()
            print(f'  {tag} push 第 {i} 次失败: {last.splitlines()[-1] if last else "未知错误"}')
    return False, last


def main():
    _fix_stdout()
    ap = argparse.ArgumentParser(description='提交 + 打版本标签 + 推送')
    ap.add_argument('message', help='提交说明，例如 "fix: 修复 xxx"')
    ap.add_argument('--no-push', action='store_true', help='只提交和打标签，不推送')
    ap.add_argument('--force', action='store_true', help='跳过安全闸（慎用）')
    args = ap.parse_args()

    if not git(['rev-parse', '--is-inside-work-tree'], check=False):
        raise SystemExit('不是 git 仓库: ' + ROOT)

    git(['add', '-A'])
    if not staged_files():
        print('没有可提交的改动（工作区干净）')
        return

    if not args.force:
        bad = security_gate()
        if bad:
            print('安全闸拦截，未提交：')
            for b in bad:
                print('  - ' + b)
            print('处理后重试；确认无误可加 --force')
            raise SystemExit(2)

    n = len(staged_files())
    git(['commit', '-m', args.message])
    commit = git(['rev-parse', '--short', 'HEAD'])
    ver = next_version()
    git(['tag', ver])
    print(f'已提交 {commit}（{n} 个文件）')
    print(f'已打标签 {ver}')

    if args.no_push:
        print('已跳过推送（--no-push）')
        return

    ok, out = push_retry([])
    if not ok:
        print('分支推送失败；本地提交和标签已保存，稍后手动执行: git push && git push origin ' + ver)
        raise SystemExit(3)
    ok, out = push_retry(['origin', ver])
    if not ok:
        print('标签推送失败；稍后手动执行: git push origin ' + ver)
        raise SystemExit(3)
    print(f'已推送 origin/main 与 {ver}')
    u = git(['remote', 'get-url', 'origin'], check=False)
    if u.startswith('git@'):
        u = 'https://' + u.split('@', 1)[1].replace(':', '/', 1)
    if u.endswith('.git'):
        u = u[:-4]
    print(f'版本页: {u}/tree/{ver}' if u else f'版本标签: {ver}')


if __name__ == '__main__':
    main()
