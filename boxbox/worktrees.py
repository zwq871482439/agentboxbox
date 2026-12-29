"""盒子给每张代码卡开的 git 副本（worktree）：两张卡并行改同一个仓库不互相踩。

什么时候开、什么时候收由调度器按卡上的 worktree_by_box 决定，这里只管开和收。
卡号要进调度锁才取得到（按库里最大号 + 1 算，没插进库前别的派活会拿到同一个号），
所以副本先用临时名开在锁外、锁里取到卡号再改名。分支 bx/<卡号> 从主检出当前 HEAD 分出，
放在 <worktree_root>/<项目名>/<卡号>（设置 worktree_root 可改，默认空 = data/worktrees）；
收的时候有没提交的改动就不删（分支本来也留着，合不合由编程助手 / 用户定）。
"""
from __future__ import annotations

import os
import pathlib
import secrets
import subprocess

from . import config, i18n, projects, tmpdir
from .dispatcher_util import _git_repo_info


def _git(cwd: str, args: list[str]) -> tuple[int, str]:
    """git 用参数列表调，不走 shell、不弹窗、带超时。返回 (退出码, 输出)。"""
    try:
        p = subprocess.run(["git", "-C", str(cwd)] + args, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=120, shell=False,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError) as e:
        return 1, str(e)
    return p.returncode, ((p.stdout or "") + (p.stderr or "")).strip()


def branch(task_id: str) -> str:
    """这张卡的副本用的分支名。"""
    return "bx/" + str(task_id)


def _root() -> pathlib.Path:
    """副本放哪：设置 worktree_root 可改（默认空 = data/worktrees）。"""
    r = str(config.settings().get("worktree_root") or "").strip()
    return pathlib.Path(r) if r else config.DATA / "worktrees"


def _same_dir(a: str, b: str) -> bool:
    return bool(a) and bool(b) and \
        os.path.normcase(os.path.normpath(os.path.abspath(a))) == os.path.normcase(os.path.normpath(os.path.abspath(b)))


def _why(out: str, rc: int) -> str:
    """git 报的哪一句给用户看：最后一段非空输出，没有就只剩退出码。"""
    lines = [ln for ln in (out or "").splitlines() if ln.strip()]
    return lines[-1][:160] if lines else i18n.t("api.git_exit", i18n.lang(), code=rc)


def prepare(by: str, card: dict, wrote_cwd: bool) -> tuple[dict | None, str]:
    """这张代码卡该由盒子开一份 git 副本就先用临时名开好（调度锁外，卡号还没取到）。

    开的条件：代码卡，派活的编程助手绑了 git 项目，并且卡上没写 cwd（直接用项目的副本），
    或写的正好是项目主检出（换成副本，回话说一声）。写了别的 worktree / 子目录、文档任务、
    不是 git 仓库的项目、没绑项目 → 不开。返回 (计划, 给 warnings 的话)：没开 (None, "")，
    想开没开成 (None, 一句为什么)，开好了 (计划, "")。计划在锁里 adopt() 改成正式名，
    锁里提前返回的地方 discard() 收掉，别留垃圾。"""
    if (card.get("expected_output") or {}).get("kind") != "code":
        return None, ""
    proj = projects.leader_project(by)
    if proj is None or not str(proj.get("key") or "").startswith("git:"):
        return None, ""
    root = str(proj.get("root") or "")
    if not root or not os.path.isdir(root):
        return None, ""
    took_main = _same_dir(str(card.get("cwd") or ""), root)
    if wrote_cwd and not took_main:
        return None, ""
    rand = secrets.token_hex(4)
    parent = _root() / str(proj.get("name") or "project")
    temp = parent / ("pending-" + rand)
    br = branch("pending-" + rand)
    rc, out = _git(root, ["worktree", "add", "-b", br, str(temp), "HEAD"])
    if rc != 0:
        return None, i18n.t("ev.worktree_failed", i18n.lang(), why=_why(out, rc))
    return {"temp": str(temp), "parent": parent, "branch": br, "root": root, "wrote_cwd": bool(wrote_cwd)}, ""


def adopt(plan: dict, task_id: str, card: dict) -> str:
    """锁里取到卡号以后：把临时副本改成正式名（worktree move + branch -m，都是改名，很快），
    路径写回 card["cwd"]、卡上记 worktree_by_box。改不成就用临时名（照样能用），说一句；
    分支改不了名就把真名记在卡上（worktree_branch），交付单按真名说。"""
    lg = i18n.lang()
    final = str(plan["parent"] / str(task_id))
    path, br, why = final, branch(task_id), ""
    rc, out = _git(plan["root"], ["worktree", "move", plan["temp"], final])
    if rc != 0:
        path, why = plan["temp"], _why(out, rc)
    rc, out = _git(path, ["branch", "-m", plan["branch"], br])
    if rc != 0:
        br, why = plan["branch"], why or _why(out, rc)
    card["cwd"] = path
    card["worktree_by_box"] = True
    if br != branch(task_id):
        card["worktree_branch"] = br
    if plan["wrote_cwd"]:
        return i18n.t("ev.worktree_opened", lg, path=path, branch=br)
    if why:
        return i18n.t("ev.worktree_pending", lg, path=path, branch=br, why=why)
    return ""


def discard(plan: dict) -> None:
    """锁里提前返回（查重命中、没有运行器……）的时候把刚开的临时副本收掉，别留垃圾。"""
    _git(plan["root"], ["worktree", "remove", "--force", plan["temp"]])
    _git(plan["root"], ["branch", "-D", plan["branch"]])


def retract(store, task_id: str, card: dict, station: str = "") -> None:
    """卡还没插进库就回掉了（交换文件太长这条锁里提前返回，副本已改成正式名）：
    连分支一起收掉，别留没人认的垃圾；没开副本的卡（普通卡）什么都不动。"""
    if not (card or {}).get("worktree_by_box"):
        return
    # 主检出得在 release 删完目录之前问好，删完就问不到了
    root = _main_root(str(card.get("cwd") or ""))
    release(store, task_id, card, station)
    if root:
        # 副本有没提交的改动时 release 会留着它：那个分支还 checkout 在它上，git 拒绝删，正好
        _git(root, ["branch", "-D", str(card.get("worktree_branch") or branch(task_id))])


def release(store, task_id: str, card: dict, station: str = "") -> None:
    """卡收尾（完成 / 撤掉）时收掉盒子开的副本：干净的先拆目录联接再删目录、然后 prune；
    有没提交的改动不删，记一条事件（交付单里也会带这句）。失败 / 中断的不收，留着查、接着做。"""
    if not (card or {}).get("worktree_by_box"):
        return
    path = str((card or {}).get("cwd") or "")
    if not path:
        return
    root = _main_root(path)
    if _dirty(path):
        store.event("worktree_kept", i18n.t("delivery.worktree_kept", i18n.lang(), path=path), station, task_id,
                    data={"path": path})
        return
    # rmtree_safe 碰到目录联接和符号链接只删链接本身，不进到它指的目录里
    tmpdir.rmtree_safe(path, ignore_errors=True)
    if root and os.path.isdir(root):
        _git(root, ["worktree", "prune"])


def drop(card: dict) -> None:
    """用户点了「删掉副本」：把盒子开的副本删掉（分支留着）。有没提交的改动也删 —— 用户自己确认过。"""
    path = str((card or {}).get("cwd") or "")
    if not path:
        return
    root = _main_root(path)          # 删之前问好主检出，删完就问不到了
    tmpdir.rmtree_safe(path, ignore_errors=True)
    if root and os.path.isdir(root):
        _git(root, ["worktree", "prune"])


def _main_root(path: str) -> str:
    """这个副本所属仓库的主检出（prune 要在它上面跑）；拿不到 → ""。"""
    info = _git_repo_info(path)
    if info is None:
        return ""
    common, top = info[0], info[1]
    return os.path.dirname(common) if os.path.basename(common) == ".git" else top


_CACHE_DIRS = ("__pycache__", ".pytest_cache")   # 跑测试留下的缓存：项目没写进 .gitignore 也不算改动，不然每份副本都留着


def _dirty(path: str) -> bool:
    """副本里有没提交的改动或没跟踪的文件吗（.gitignore 忽略的、测试缓存目录不算）。
    git 问不出来就当有：删错了找不回来，留着顶多占点地方。"""
    if not os.path.isdir(path):
        return False
    rc, out = _git(path, ["status", "--porcelain", "--untracked-files=all"])
    if rc != 0:
        return True
    for ln in out.splitlines():
        parts = ln[3:].strip().strip('"').replace("\\", "/").split("/")
        if ln.strip() and not (ln.startswith("?? ") and any(p in _CACHE_DIRS for p in parts)):
            return True
    return False
