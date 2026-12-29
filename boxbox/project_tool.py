"""编程助手的 project 工具：看你管的项目、加减规矩、登记测试命令。

只改调它的那个编程助手自己绑的项目；没绑项目就说清楚怎么绑。
"""
from __future__ import annotations

from . import i18n, projects

ACTIONS = ("show", "add_rule", "remove_rule", "set_test_cmd", "set_prep_cmd")


def call(d, station: str, args: dict) -> dict:
    lg = d.lang_of(station)
    action = str((args or {}).get("action") or "")
    if action not in ACTIONS:
        return {"ok": False, "code": "bad_action",
                "text": i18n.t("tool.project_bad_action", lg, list=i18n.t("list.sep", lg).join(ACTIONS))}
    proj = projects.leader_project(station)
    if proj is None:
        return {"ok": False, "code": "no_project", "text": i18n.t("tool.project_no_bind", lg)}
    pid = str(proj.get("id") or "")
    if action == "show":
        return {"ok": True, "project": _view(proj)}
    text = str((args or {}).get("text") or "").strip()
    if action == "add_rule" and not text:
        return {"ok": False, "code": "bad_args", "text": i18n.t("tool.project_need_text", lg)}
    if action == "remove_rule":
        return _remove_rule(d, station, proj, args)
    if action == "add_rule":
        rules = list(proj.get("rules") or []) + [text]
        got = projects.update(pid, rules=rules)
        what = i18n.t("tool.project.what_rules", lg)
    elif action == "set_test_cmd":
        got = projects.update(pid, test_cmd=text)
        what = i18n.t("tool.project.what_test_cmd", lg)
    else:
        got = projects.update(pid, prep_cmd=text)
        what = i18n.t("tool.project.what_prep_cmd", lg)
    if got is None:
        return {"ok": False, "code": "no_project", "text": i18n.t("tool.project_no_bind", lg)}
    d.store.event("project_changed", i18n.t("ev.project_changed", lg, root=got.get("root") or "", what=what), station)
    return {"ok": True, "project": _view(got), "text": i18n.t("tool.project_done", lg, what=what)}


def _remove_rule(d, station: str, proj: dict, args: dict) -> dict:
    """删掉第几条规矩（从 1 数）。"""
    lg = d.lang_of(station)
    try:
        idx = int((args or {}).get("index") or 0)
    except (TypeError, ValueError):
        idx = 0
    rules = list(proj.get("rules") or [])
    if idx < 1 or idx > len(rules):
        return {"ok": False, "code": "bad_index", "text": i18n.t("tool.project_bad_index", lg, n=len(rules))}
    rules.pop(idx - 1)
    got = projects.update(str(proj.get("id") or ""), rules=rules)
    if got is None:
        return {"ok": False, "code": "no_project", "text": i18n.t("tool.project_no_bind", lg)}
    what = i18n.t("tool.project.what_rules", lg)
    d.store.event("project_changed", i18n.t("ev.project_changed", lg, root=got.get("root") or "", what=what), station)
    return {"ok": True, "project": _view(got), "text": i18n.t("tool.project_done", lg, what=what)}


def _view(proj: dict) -> dict:
    """给编程助手看的项目：根目录、规矩（带序号）、测试命令、准备命令。"""
    rules = list(proj.get("rules") or [])
    return {"id": proj.get("id"), "root": proj.get("root") or "", "name": proj.get("name") or "",
            "rules": ["%d. %s" % (i + 1, r) for i, r in enumerate(rules)],
            "test_cmd": proj.get("test_cmd") or "", "prep_cmd": proj.get("prep_cmd") or ""}
