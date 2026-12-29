"""项目：一个 git 仓库（它的几个 worktree 算同一个），或者不是仓库的一个文件夹。

编程助手绑一个项目；项目上挂着项目规矩、测试命令、准备命令，派进这个项目的卡都用它们。
存在 data/projects.json，不写进用户仓库。按「仓库的公共 git 目录」认项目：卡在主检出还是在哪个 worktree 里干，都是同一个项目。
"""
from __future__ import annotations

import hashlib
import json
import os
import pathlib

from . import config

FILE = "projects.json"
FIELDS = ("rules", "test_cmd", "test_timeout_s", "build_cmd", "prep_cmd")   # 项目上能改的东西（id、根目录、怎么认它由盒子定）
RULES_MAX = 30
RULE_CHARS = 200


_KEY_CACHE: dict[str, tuple[str, str]] = {}   # 路径 → (认项目的键, 根目录)：问一次 git 不便宜，同一个路径只问一次


def _key_of(path) -> tuple[str, str] | None:
    """(认项目用的键, 给人看的根目录)。git 仓库按公共 git 目录认；不是仓库按这个文件夹本身认。拿不到 → None。"""
    if not path or not os.path.isdir(str(path)):
        return None
    ck = os.path.normcase(os.path.abspath(str(path)))
    hit = _KEY_CACHE.get(ck)
    if hit is not None:
        return hit
    from .dispatcher_util import _git_repo_info  # 局部导入：dispatcher_util 也引 config
    info = _git_repo_info(str(path))
    if info is not None:
        common, top, _prefix = info
        # 公共 git 目录是 <主检出>/.git 时，主检出才是给人看的根；裸仓库之类就用当前工作树
        root = os.path.dirname(common) if os.path.basename(common) == ".git" else top
        out = ("git:" + common, str(pathlib.Path(root).resolve()).replace("\\", "/"))
    else:
        real = os.path.normcase(os.path.normpath(os.path.abspath(str(path))))
        out = ("dir:" + real, str(pathlib.Path(path).resolve()).replace("\\", "/"))
    _KEY_CACHE[ck] = out
    return out


def load() -> list[dict]:
    doc = config._read_json(config.DATA / FILE, None) or {}
    items = doc.get("projects") if isinstance(doc, dict) else None
    return [p for p in (items or []) if isinstance(p, dict) and p.get("id")]


def save(items: list[dict]) -> None:
    config._write_json(config.DATA / FILE, {"version": 1, "projects": list(items)})


def get(pid: str) -> dict | None:
    return next((p for p in load() if p.get("id") == pid), None)


def _match(items, key):
    """这个键对上一个已登记的项目吗（不是仓库的项目按文件夹认：子目录也算它的）。"""
    for p in items:
        if p.get("key") == key:
            return p
        if key.startswith("dir:") and str(p.get("key") or "").startswith("dir:"):
            base = str(p["key"])[4:]
            if key[4:] == base or key[4:].startswith(base.rstrip(os.sep) + os.sep):
                return p
    return None


def for_path(path) -> dict | None:
    """这个文件夹属于哪个已登记的项目（在主检出、worktree、子目录里都算）；没有 → None。"""
    hit = _key_of(path)
    if hit is None:
        return None
    return _match(load(), hit[0])


def names_for_paths(paths) -> dict[str, str]:
    """一批文件夹 → 项目名（给人看的）。项目清单只读一次，同一个文件夹只问一次 git。"""
    items = load()
    out: dict[str, str] = {}
    for path in paths:
        if path in out:
            continue
        hit = _key_of(path)
        proj = _match(items, hit[0]) if hit else None
        out[path] = str(proj.get("name") or "") if proj else ""
    return out


def names_for_cards(cards) -> list[str]:
    """一批卡 → 项目名。卡上记了 project_id 就用它（盒子开的副本收掉以后按路径认不出来），没记的老卡按工作目录认。"""
    by_id = {p.get("id"): str(p.get("name") or "") for p in load()}
    paths = names_for_paths([str(c.get("cwd") or "") for c in cards if not by_id.get(c.get("project_id"))])
    return [by_id.get(c.get("project_id")) or paths.get(str(c.get("cwd") or ""), "") for c in cards]


def ensure(path) -> dict | None:
    """这个文件夹的项目：登记过就用登记的，没有就新登记一个。不是文件夹 → None。"""
    with config._WRITE_LOCK:
        got = for_path(path)
        if got is not None:
            return got
        hit = _key_of(path)
        if hit is None:
            return None
        key, root = hit
        pid = "p-" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:8]
        proj = {"id": pid, "key": key, "root": root, "name": os.path.basename(root.rstrip("/")) or root, "rules": []}
        save(load() + [proj])
        return proj


def guess_test_cmd(root) -> str:
    """猜这个项目该怎么跑测试命令（只猜，不自动登记）。"""
    r = pathlib.Path(str(root or ""))
    if not r.is_dir():
        return ""
    if ((r / "pyproject.toml").is_file() or (r / "setup.cfg").is_file()) and (r / "tests").is_dir():
        return "python -m pytest -q"
    pkg = r / "package.json"
    if pkg.is_file():
        try:
            doc = json.loads(pkg.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return ""
        scripts = doc.get("scripts") if isinstance(doc, dict) else None
        if isinstance(scripts, dict) and str(scripts.get("test") or "").strip():
            return "npm test"
    return ""


def leader_project(station_id: str) -> dict | None:
    """这个编程助手绑的项目（工位上记着项目 id；没绑或项目没了 → None）。"""
    st = config.station(station_id)
    pid = str((st or {}).get("project") or "")
    return get(pid) if pid else None


def bind_station(station_id: str, pid: str) -> bool:
    """把工位绑到项目上（写进 stations.json）。没有这个工位 → False。"""
    with config._WRITE_LOCK:
        items = config.stations()
        hit = False
        for s in items:
            if s.get("id") == station_id:
                s["project"] = pid
                hit = True
        if hit:
            config.save_stations(items)
    return hit


def bind_leader(station_id: str, folder: str) -> tuple[dict | None, str]:
    """编程助手绑到这个文件夹的项目。文件夹不存在 → (None, "no_folder")；不是编程助手 → (None, "not_leader")。"""
    st = config.station(station_id)
    if st is None or st.get("role") != "leader":
        return None, "not_leader"
    proj = ensure(folder)
    if proj is None:
        return None, "no_folder"
    bind_station(station_id, proj["id"])
    return proj, ""


def update(pid: str, **fields) -> dict | None:
    """改项目上的东西（只认 FIELDS 里的）。规矩去空、去重、限条数和长度。没有这个项目 → None。"""
    with config._WRITE_LOCK:
        items = load()
        proj = next((p for p in items if p.get("id") == pid), None)
        if proj is None:
            return None
        for k, v in fields.items():
            if k not in FIELDS:
                continue
            if k == "rules":
                seen, out = set(), []
                for r in v or []:
                    s = " ".join(str(r or "").split())[:RULE_CHARS]
                    if s and s not in seen:
                        seen.add(s)
                        out.append(s)
                proj["rules"] = out[:RULES_MAX]
            elif k == "test_timeout_s":
                try:
                    proj[k] = max(0, int(v or 0))
                except (TypeError, ValueError):
                    pass
            else:
                proj[k] = str(v or "").strip()
        save(items)
        return proj


def by_leader(rows) -> dict[str, dict[str, str]]:
    """(编程助手, 工作目录) → {编程助手: {认项目的键: 根目录}}。
    盒子自己的默认目录（data 下面、不是仓库）不算项目；盒子开的副本（data/worktrees 下）按它所属的仓库算。"""
    data = os.path.normcase(os.path.abspath(str(config.DATA)))
    out: dict[str, dict[str, str]] = {}
    for leader, cwd in rows:
        hit = _key_of(cwd)
        if hit is None:
            continue
        if hit[0].startswith("dir:") and os.path.normcase(os.path.abspath(str(cwd))).startswith(data):
            continue
        out.setdefault(leader, {})[hit[0]] = hit[1]
    return out


OPEN_DONE = ("done", "accepted", "cancelled", "failed")       # 这几种卡不挪：交回不会再来了


def move_open_tasks(store, pid: str, to_leader: str) -> list[str]:
    """这个项目里还没完的卡，交回改送给 to_leader（新开的编程助手）。改的是任务表的派活人：之后的交回、确认都跟着走。"""
    moved = []
    for t in store.list_tasks(limit=100000):
        if t.get("state") in OPEN_DONE or t.get("dispatcher") == to_leader:
            continue
        proj = for_path(str((t.get("card") or {}).get("cwd") or ""))
        if proj is not None and proj.get("id") == pid:
            store.update_task(t["id"], dispatcher=to_leader)
            moved.append(t["id"])
    return moved
