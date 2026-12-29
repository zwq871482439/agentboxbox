# -*- coding: utf-8 -*-
"""项目测试：代码任务交回时，盒子在后台跑一遍项目登记的测试命令。

整台电脑同一时间只跑一个项目测试，其余排队。测试可能跑好几分钟，
不能放在看门狗线程里跑（那儿还管着别只猫的心跳和卡住检查），所以另起一个后台线程；
跑完再回到原来的流程：过了照旧往下走（自动检查、验收），不过自动退回给帮手。

跑没跑、跑的结果都写在这张卡的目录下（project-test.json），交付单从那儿读，不加数据库列。
"""
from __future__ import annotations

import json
import os
import subprocess
import threading
import time

from . import i18n, procjob, projects, tasks, tmpdir

DEFAULT_TIMEOUT_S = 900      # 项目没登记 test_timeout_s 时的上限（秒）
OUT_LINES = 30               # 结果里留最后多少行输出
RESULT_FILE = "project-test.json"

_cv = threading.Condition()
_queue: list[dict] = []       # 排好序的：头一个跑着，后面等着
_inflight = 0                 # 命令跑完了、收尾还没做完的条数
_worker: threading.Thread | None = None


def _timeout_of(proj: dict) -> int:
    try:
        n = int(str(proj.get("test_timeout_s") or 0))
    except (TypeError, ValueError):
        n = 0
    return n if n > 0 else DEFAULT_TIMEOUT_S


def _plan(card: dict) -> dict | None:
    """这张卡要不要跑项目测试：要跑给 {cmd, cwd, timeout_s}，不跑给 None。"""
    if str((card.get("expected_output") or {}).get("kind") or "") != "code":
        return None
    proj = projects.for_path(str(card.get("cwd") or ""))
    cmd = str((proj or {}).get("test_cmd") or "").strip()
    if not cmd:
        return None
    return {"cmd": cmd, "cwd": str(card.get("cwd") or ""), "timeout_s": _timeout_of(proj or {})}


def enqueue(d, task_id: str) -> bool:
    """这张卡要不要跑项目测试：要跑就排进队列（返回 True）；不跑就写下没跑的原因（返回 False）。"""
    t = d.store.get_task(task_id)
    card = (t or {}).get("card") or {}
    lg = d.lang()
    if str((card.get("expected_output") or {}).get("kind") or "") != "code":
        return False                       # 不是代码任务：项目测试跟它没关系
    no_test = str(card.get("no_test") or "").strip()
    if no_test:
        _save(task_id, {"status": "skip", "reason": no_test, "cmd": "", "at": _now()})
        return False
    p = _plan(card)
    if p is None:
        return False                       # 项目没登记命令：没有项目测试可跑
    global _worker
    with _cv:
        if any(e["task_id"] == task_id for e in _queue):
            return True                    # 已经在队列里了：别排两次
        ahead = len(_queue)                 # 排在它前面的测试数
        _queue.append({"task_id": task_id, "d": d, "state": "waiting", "started": 0.0,
                       "round": int((t or {}).get("round") or 1), **p})
        _cv.notify_all()
        if _worker is None or not _worker.is_alive():
            _worker = threading.Thread(target=_loop, name="boxbox-project-test", daemon=True)
            _worker.start()
    try:
        d.store.event("project_test_wait", i18n.t("ev.project_test_wait", lg, n=ahead),
                      (t or {}).get("assignee"), task_id)
    except Exception:  # noqa: BLE001 - 记事件失败不能挡着这张卡
        pass
    return True


def waiting(d) -> list[dict]:
    """在等 / 在跑的项目测试：待办里显示用。ahead 是它在整条队列里的位置（前面还有几个）。"""
    now = time.time()
    out = []
    with _cv:
        for i, e in enumerate(_queue):
            if e["d"] is not d:
                continue
            out.append({"task_id": e["task_id"], "state": e["state"], "ahead": i,
                        "minutes": int((now - e["started"]) // 60) if e["state"] == "running" else 0})
    return out


def pending() -> int:
    """还没处理完的条数（排队 + 跑着 + 收尾中）。"""
    with _cv:
        return len(_queue) + _inflight


def result(task_id: str) -> dict:
    """这张卡的项目测试结果（跑完才有）。"""
    try:
        doc = json.loads((tasks.card_dir(task_id) / RESULT_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return doc if isinstance(doc, dict) else {}


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def _run(entry: dict) -> dict:
    """跑这条测试命令。返回结果 dict（status: pass / fail / timeout）。"""
    cmd = entry["cmd"]
    tmp = tmpdir.card_tmp(entry["task_id"])
    env = dict(os.environ)
    env["TEMP"] = str(tmp)
    env["TMP"] = str(tmp)
    kwargs = dict(procjob.popen_kwargs())
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.Popen(cmd, shell=True, cwd=entry["cwd"] or None, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, env=env, **kwargs)
    except OSError as e:
        return {"status": "fail", "exit": -1, "cmd": cmd, "output": [str(e)],
                "started_at": entry["started"], "ended_at": time.time()}
    try:
        out, _ = proc.communicate(timeout=entry["timeout_s"])
        code = int(proc.returncode or 0)
        status = "pass" if code == 0 else "fail"
    except subprocess.TimeoutExpired:
        # 超时了：把整棵进程树收掉（shell 底下起的孙子进程也得走），不然它还在后台跑
        procjob.kill_tree(proc)
        try:
            out, _ = proc.communicate(timeout=5)
        except Exception:  # noqa: BLE001 - 收不干净也照样记结果
            out = b""
        code = int(proc.returncode if proc.returncode is not None else -1)
        status = "timeout"
    text = (out or b"").decode("utf-8", "replace")
    lines = [ln for ln in text.splitlines() if ln.strip()]
    return {"status": status, "exit": code, "cmd": cmd, "output": lines[-OUT_LINES:],
            "started_at": entry["started"], "ended_at": time.time()}


def _save(task_id: str, res: dict) -> None:
    try:
        d = tasks.card_dir(task_id)
        d.mkdir(parents=True, exist_ok=True)
        (d / RESULT_FILE).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError:
        pass


def _loop() -> None:
    while True:
        with _cv:
            while not _queue or _queue[0]["state"] == "running":
                _cv.wait()
            entry = _queue[0]
            entry["state"] = "running"
            entry["started"] = time.time()
        try:
            res = _run(entry)
        except Exception as e:  # noqa: BLE001 - 一次测试跑炸了不能带崩核心
            res = {"status": "fail", "exit": -1, "cmd": entry["cmd"], "output": [str(e)],
                   "started_at": entry["started"], "ended_at": time.time()}
        res["round"] = entry["round"]
        _save(entry["task_id"], res)
        global _inflight
        with _cv:
            _queue.pop(0)
            _inflight += 1
            _cv.notify_all()
        try:
            entry["d"]._project_test_done(entry["task_id"], res)
        except Exception:  # noqa: BLE001 - 收尾失败不能带崩核心
            pass
        finally:
            with _cv:
                _inflight -= 1
                _cv.notify_all()
