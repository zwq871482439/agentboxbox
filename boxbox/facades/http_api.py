"""页面和静态文件之外的接口：/api/* 和 /rpc/*。"""
from __future__ import annotations

import os
import re
import threading
import urllib.parse

from .. import (
    __version__,
    accounts,
    capabilities,
    config,
    connectors,
    efficiency,
    i18n,
    pi_catalog,
    pi_config,
    projects,
    providers,
    quota,
    runlog,
    scenes,
    tmpdir,
    tokens,
    worktrees,
)
from .. import live as live_view
from ..store import now_iso
from .http_const import (
    COPY_DECOR,
    COPY_SKIP,
)
from .http_core import _meta, _onboard_state, _task_view, normalize_role, running_task_ids, settings_patch
from .http_stations import _copy_name, _is_git_repo, _make_worktree, _running_cards, _station_detail, _station_errors, _summon


def handle_get(h, u, q):
    """GET 的 /api/* 路由。"""
    d = h.core.d
    store = d.store
    core_url = "http://127.0.0.1:%d" % h.server.server_port
    try:
            if u.path == "/api/stations":
                return h._json({"stations": d.board()})
            if u.path == "/api/stations/detail":                # 工位详情（查看详情抽屉）：完整配置（不含 key）+ 连接 + 调度记录 + 余量
                detail, code = _station_detail(d, (q.get("id") or [""])[0])
                return h._json(detail, code)
            if u.path == "/api/stations/live":
                return h._json(live_view.follow(d, (q.get("id") or [""])[0]))
            if u.path == "/api/tasks":
                rows = store.list_tasks(state=(q.get("state") or [None])[0], limit=int((q.get("limit") or ["200"])[0]))
                names = projects.names_for_cards([t.get("card") or {} for t in rows])
                return h._json({"tasks": [{k: t.get(k) for k in ("id", "title", "kind", "assignee", "state", "round", "dispatcher", "created_at", "updated_at")}
                                             | {"wait_reason": (t.get("card") or {}).get("wait_reason"),   # 排队原因（等这只猫腾出手 / 等接口）
                                                "wait_text": d.wait_text(t),   # 只有真在排队才写，跟卡详情同一句
                                                "project": name}   # 这张卡在哪个项目里
                                             for t, name in zip(rows, names, strict=True)]})
            m = re.match(r"^/api/tasks/(\d{8}-\d{3})$", u.path)
            if m:
                t = store.get_task(m.group(1))
                if not t:
                    return h._json({"error": "not found"}, 404)
                view = _task_view(store, t, d)
                view["copy"] = _copy_view(t)
                view["project"] = projects.names_for_cards([t.get("card") or {}])[0]
                return h._json({"task": view})
            if u.path == "/api/todo":
                return h._json(d.todo())
            if u.path == "/api/interrupted":                # 上次退出 / 崩溃时中断的卡（这批还没问过用户）
                cards = d.interrupted_cards()
                return h._json({"cards": cards, "count": len(cards)})
            if u.path == "/api/timeline":
                return h._json({"runs": store.recent_runs(int((q.get("limit") or ["50"])[0])), "events": store.events(int((q.get("limit") or ["100"])[0]))})
            if u.path == "/api/tokens":
                return h._json(tokens.summary(store, days=int((q.get("days") or ["7"])[0]), lang=i18n.lang()))
            if u.path == "/api/efficiency":
                return h._json(efficiency.report(store, days=(q.get("days") or ["7"])[0],
                                                 dispatcher=(q.get("dispatcher") or [""])[0] or None,
                                                 goal=(q.get("goal") or [""])[0] or None))
            if u.path == "/api/capabilities":
                return h._json(capabilities.report(store, i18n.lang()))
            if u.path == "/api/providers":                  # 服务商清单（models.dev 快照）；lite=1 只要元信息
                if (q.get("lite") or ["0"])[0] in ("1", "true"):
                    return h._json(providers.meta())
                return h._json(providers.list_doc())
            if u.path == "/api/settings":
                return h._json(config.settings())
            if u.path == "/api/tmp":                            # 临时文件占多大
                return h._json({"bytes": tmpdir.size_bytes()})
            if u.path == "/api/data":                           # data\ 占多大，其中运行记录多少；正在整理没有
                return h._json(runlog.usage())
            if u.path == "/api/onboard/state":                  # 首页 / Onboard 都用它推导当前步骤
                return h._json(_onboard_state(d))
            if u.path == "/api/onboard/progress":                # 上岗进度（§5）：刷新、关掉后接着走
                return h._json(dict(ok=True, **config.onboard_progress()))
            if u.path == "/api/stations_def":
                return h._json({"stations": config.stations()})
            if u.path == "/api/projects":                        # 帮手页：编程助手管哪个项目、规矩、测试命令
                return h._json({"ok": True, "projects": [{k: p.get(k) for k in ("id", "root", "name") + projects.FIELDS}
                                                         for p in projects.load()]})
            m = re.match(r"^/api/projects/([^/]+)/guess$", u.path)
            if m:                                        # 猜这个项目该怎么跑测试（只猜，不自动登记）
                proj = projects.get(m.group(1))
                if proj is None:
                    return h._json({"error": "not found"}, 404)
                return h._json({"test_cmd": projects.guess_test_cmd(proj.get("root") or "")})
            if u.path == "/api/accounts":                       # 模型平台账号：不带 key，只说有没有、谁在用
                return h._json({"ok": True, "accounts": accounts.view()})
            m = re.match(r"^/api/exchange/([^/]+)/log$", u.path)
            if m:                                              # 文件档工位的交换记录（onboard v0.2 §6）
                sid = urllib.parse.unquote(m.group(1))
                if config.station(sid) is None:
                    return h._json({"ok": False, "code": "station_unknown",
                                    "text": i18n.t("api.station_unknown", i18n.lang(), sid=sid)}, 404)
                return h._json({"station": sid, "items": store.exchange_log(sid, 20)})
            if u.path == "/api/health":
                return h._json({"ok": True, "now": now_iso(), "app_version": __version__})
            if u.path == "/api/doctor":
                from .. import doctor
                core_url = "http://127.0.0.1:%d" % h.server.server_port
                lg = i18n.lang()
                checks = doctor.run(core_url=core_url, project_dir=config.project_dir(),
                                    leader_client=d.leader_client(), lang=lg)
                sm = doctor.summary(checks)
                out = {"checks": [c.__dict__ for c in checks], "summary": sm}
                if (q.get("text") or ["0"])[0] in ("1", "true"):
                    out["text"] = doctor.diagnostics_text(checks, lang=lg,
                                                          extra={"core": core_url, "data": str(config.DATA)})
                return h._json(out)
            if u.path == "/api/connectors":
                sid = (q.get("station") or [""])[0]
                out = []
                for key, entry in connectors.load().items():
                    item = dict(entry, client=key)
                    if sid:
                        try:
                            item["status"] = connectors.status(key, project_dir=config.project_dir())
                        except Exception as e:  # noqa: BLE001
                            item["status"] = {"error": str(e)}
                    out.append(item)
                return h._json({"clients": out, "project_dir": config.project_dir(), "core": core_url})
            if u.path == "/api/connectors/check":
                # 等首领报到时的排查：只读看一眼 Cursor 是不是把 boxbox 关了（不列、不写别的软件的配置）
                sid = (q.get("station") or [""])[0]
                return h._json({"ok": True, "cursor_disabled": connectors.cursor_boxbox_disabled(),
                                   "mcp_url": connectors.mcp_url(sid, core_url) if sid else ""})
            if u.path == "/api/connectors/snippet":
                client = (q.get("client") or [""])[0]
                sid = (q.get("station") or [""])[0]
                if client not in connectors.load() or not sid:
                    return h._json({"ok": False, "code": "bad_args", "text": i18n.t("api.need_client_station", i18n.lang())}, 400)
                entry = connectors.load()[client]
                out = {"ok": True, "client": client, "snippet": connectors.snippet(client, sid, core_url),
                       "format": entry.get("format"), "config_path": entry.get("config_path"),
                       "mcp_menu_hint": connectors.hint_text(client, "menu", i18n.lang())}
                # 安装命令 / 一键链接：connectors.json 里写了这家才给，其余客户端照旧只有片段
                for key, val in (("install_cmd", connectors.setup_cmd(client, sid, core_url)),
                                 ("install_link", connectors.setup_link(client, sid, core_url)),
                                 ("dispatch_link", connectors.dispatch_link(client))):
                    if val:
                        out[key] = val
                return h._json(out)
            m = re.match(r"^/api/summon/(.+)$", u.path)
            if m:
                st = config.station(urllib.parse.unquote(m.group(1)))
                if st is None:
                    return h._json({"ok": False, "code": "station_unknown"}, 404)
                lang = (q.get("lang") or [i18n.lang()])[0]
                return h._json(dict(ok=True, **_summon(st, core_url, "en" if lang == "en" else "zh")))
            if u.path == "/api/pi/check":
                st = config.station((q.get("station") or [""])[0])
                if st is None or st.get("client") != "pi":
                    return h._json({"ok": False, "code": "station_unknown",
                                "text": i18n.t("api.not_pi", i18n.lang())}, 404)
                from ..runners.pi import PiOnceRunner
                runner = PiOnceRunner(st)
                # 默认真发一句最短的话（填错的 key 也会显示「连上了」）；live=0 只做本地检查（工位抽屉刷新用）
                live = (q.get("live") or ["1"])[0] not in ("0", "false")
                state, reason = runner.live_check() if live else runner.preflight()
                rec = {"state": state, "text": reason, "checked_at": now_iso()}   # 工位抽屉要显示最近一次检测时间
                h.core.d.store.kv_set("picheck:" + st["id"], rec)
                return h._json({"ok": state == "ok", **rec, "provider": pi_config.provider_name(st["id"]),
                                   "host": pi_config.host_of(st.get("pi") or {})})
            if u.path == "/api/office":
                try:
                    from .. import office_feed
                except ImportError:
                    return h._json({"error": i18n.t("api.office_feed_missing", i18n.lang())}, 404)
                meta = _meta(d)
                rows = store.events(40)
                assignee_of = {}
                for e in rows:
                    tid = e.get("task_id")
                    if tid and tid not in assignee_of:
                        t = store.get_task(tid)
                        assignee_of[tid] = t["assignee"] if t else None
                pend = config.pending_open_station()      # 第 6 条：刚招、还在开箱的工位（办公室先不画）
                if pend and store.tasks_of_station(pend, 1):
                    pend = ""                            # 已经接过活的猫一律照画，别再藏着
                stations_def = config.stations()
                quotas = {}
                for st in stations_def:
                    sid = str(st.get("id") or "")
                    if not sid or not st.get("enabled", True) or str((st.get("quota") or {}).get("mode") or "off") == "off":
                        continue
                    res = quota.read(store, st)
                    if isinstance(res, dict):
                        quotas[sid] = res
                feed = office_feed.build(meta, d.board(), d.todo(), tokens.summary(store, days=1, lang=i18n.lang()),
                                         stations_def,
                                         events=office_feed.office_events(rows, assignee_of),
                                         scenes=scenes.compute(store, config.settings()),
                                         pending_open=[pend] if pend else [],
                                         quotas=quotas)
                return h._json(feed)
            return h._json({"error": "not found"}, 404)
    except Exception as e:  # noqa: BLE001
        return h._json({"error": str(e)}, 500)


def handle_post(h, u, body):
    """POST 的 /api/* 和 /rpc/* 路由。"""
    try:
        if u.path == "/api/shutdown":                    # 核心自己收工：和托盘「退出」同一条路，就是 app.stop
            stop = getattr(h.server, "on_stop", None)    # 只有 app.start 起的核心挂得上
            if stop is None:
                return h._json({"ok": False, "code": "no_stopper",
                                "text": i18n.t("api.no_stopper", i18n.lang())}, 409)
            # 先把话回给调用方，隔半秒再收：app.stop 会把这个连接和数据库一起关掉
            h._json({"ok": True, "text": i18n.t("api.stopping", i18n.lang())})
            threading.Timer(0.5, stop).start()
            return None
        if u.path == "/api/window/show":                 # 又双击了一次 exe：叫已经开着的那个把窗口弹出来，不起第二个
            show = getattr(h.server, "on_show", None)    # 只有托盘起的核心挂得上（serve 起的没有窗口）
            if show is None:
                return h._json({"ok": False, "code": "no_window"}, 409)
            threading.Thread(target=show, name="boxbox-show", daemon=True).start()
            return h._json({"ok": True})
        m = re.match(r"^/api/tasks/(\d{8}-\d{3})/drop_copy$", u.path)
        if m:                                            # 用户点了「删掉副本」：只删盒子开的那份，分支留着
            return _drop_copy(h, m.group(1))
        m = re.match(r"^/api/tasks/(\d{8}-\d{3})/decide$", u.path)
        if m:                                            # 用户在看板上替首领拍板：通过 / 打回 / 再派一次 / 撤掉
            d, act = h.core.d, str(body.get("action") or "")
            note = str(body.get("note") or "").strip() or i18n.t("ev.by_user.note", i18n.lang())
            if act in ("accept", "return"):
                return h._json(d.review(m.group(1), act, note, "user"))
            if act in ("redispatch", "cancel"):
                return h._json(d.resolve(m.group(1), act, note, "user"))
            return h._json({"ok": False, "code": "bad_action", "text": i18n.t("api.bad_action", i18n.lang())}, 400)
        m = re.match(r"^/rpc/([a-z_]+)$", u.path)
        if m:
            sid = str(body.get("station") or "")
            # stdio 那条路：桥把客户端报的 clientInfo 一起带过来，核心照样归类记下
            info = (body.get("client_info") or {}) if isinstance(body.get("client_info"), dict) else {}
            if sid and info.get("name"):
                h._note_client(sid, [{"method": "initialize",
                                         "params": {"clientInfo": {"name": info.get("name")}}}], True)
            from .http_leader import begin_delivery
            begin_delivery()          # stdio 桥这条也一样：写进它的连接成功才算送到
            return h._json(h.core.call(m.group(1), sid, body.get("args") or {}))
        if u.path == "/mcp":                                  # MCP over HTTP：客户端配置里只写 url，不再起子进程占着 exe
            return h._mcp(body, (urllib.parse.parse_qs(u.query).get("station") or [""])[0])
        if u.path == "/api/scenes/ack":                      # –场景邀请的点 / 关：记进库 + 记动态，之后 feed 不再出
            action = str(body.get("action") or "")
            if action not in ("play", "dismiss"):
                return h._json({"ok": False, "code": "bad_action",
                                "text": i18n.t("api.bad_action", i18n.lang())}, 400)
            r = scenes.ack(h.core.d.store, str(body.get("id") or ""), action)
            return h._json(r, 200 if r.get("ok") else 404)
        if u.path == "/api/tmp/clean":                      # 立刻清临时文件（在跑的卡不动）
            running = running_task_ids(h.core.d.store)
            skipped = tmpdir.count_running(running)
            removed = tmpdir.clean(0, running)
            return h._json({"removed": removed, "skipped": skipped})
        if u.path == "/api/data/clean":                     # 结束的卡的运行记录：不等天数，现在就压（到天数的删）
            started = runlog.sweep_in_background(h.core.d.store, force_gzip=True)
            return h._json({"ok": True, "started": started, "cleaning": True})
        if u.path == "/api/import_old":                     # 设置页「从旧版导入」：换进旧版的猫、设置和卡
            from .. import import_old
            raw = body.get("path") if isinstance(body, dict) else ""
            out = import_old.import_from(h.core.d, raw if isinstance(raw, str) else "")
            return h._json(out, 200 if out.get("ok") else 400)
        if u.path == "/api/interrupted/resume":             # 「全部接着做」：接着上次的对话继续
            d = h.core.d
            ids = [str(i) for i in (body.get("ids") or []) if i]
            if body.get("all"):
                ids = [c["task_id"] for c in d.interrupted_cards()]
            return h._json(d.resume_interrupted(ids))
        if u.path == "/api/interrupted/dismiss":             # 「先不管」/「交给首领决定」
            d = h.core.d
            ids = [str(i) for i in (body.get("ids") or []) if i]
            if body.get("all"):
                ids = [c["task_id"] for c in d.interrupted_cards()]
            return h._json(d.dismiss_interrupted(ids, to_leader=bool(body.get("to_leader"))))
        m = re.match(r"^/api/projects/([^/]+)$", u.path)
        if m and m.group(1) != "bind":                   # 改项目上的规矩 / 测试命令 / 准备命令（bind 是绑项目，在下面）
            fields = {k: body[k] for k in projects.FIELDS if k in body}
            proj = projects.update(m.group(1), **fields)
            if proj is None:
                return h._json({"error": "not found"}, 404)
            return h._json({"ok": True, "project": proj})
        if u.path == "/api/projects/bind":                   # 编程助手绑项目：给「加一个项目」界面和测试用
            lg = i18n.lang()
            leader = str(body.get("leader") or "")
            folder = str(body.get("folder") or "").strip()
            st = config.station(leader)
            if st is None:
                return h._json({"ok": False, "code": "station_unknown",
                                "text": i18n.t("api.station_unknown", lg, sid=leader)}, 404)
            proj, why = projects.bind_leader(leader, folder)
            if proj is None:
                code = "not_leader" if why == "not_leader" else "no_folder"
                key = "api.project_not_leader" if why == "not_leader" else "api.project_no_folder"
                return h._json({"ok": False, "code": code, "text": i18n.t(key, lg, folder=folder, sid=leader)}, 400)
            moved = projects.move_open_tasks(h.core.d.store, proj["id"], leader) if body.get("move") else []
            if moved:
                h.core.d.store.event("tasks_moved", i18n.t("ev.tasks_moved", lg, n=len(moved), sid=leader, root=proj["root"]), leader)
            return h._json({"ok": True, "leader": leader, "project": proj, "moved": moved,
                            "text": i18n.t("api.project_bound", lg, sid=leader, root=proj["root"], n=len(moved))})
        if u.path == "/api/settings":
            with config._WRITE_LOCK:   # 上岗页会同时发存设置和存上岗进度：读改写三步要原子，不然丢一边
                s = config.settings()
                patch, errs = settings_patch(body, s, i18n.lang())
                if errs:
                    return h._json({"ok": False, "code": "settings_invalid",
                                    "text": i18n.t("api.settings_invalid", i18n.lang(), errs="; ".join(errs)), "errors": errs}, 400)
                s.update(patch)
                config.save_settings(s)
            return h._json(s)
        if u.path == "/api/stations_def":
            items = body.get("stations")
            if not isinstance(items, list):
                return h._json({"ok": False, "code": "bad_json"}, 400)
            config.save_stations(items)
            h.core.d.drop_idle_runners()   # 丢掉没在跑进程的运行器：在跑的卡不能误伤
            return h._json({"ok": True, "stations": config.stations()})
        if u.path == "/api/stations":                       # upsert one station (onboarding / settings)
            st = body.get("station") if isinstance(body.get("station"), dict) else body
            add_leader = bool(st.get("add_leader"))           # 工位页「再加一个首领」才带；上岗是换掉主首领
            st = {k: v for k, v in st.items() if k != "add_leader"}
            st = dict(st, role=normalize_role(st.get("role")))
            new_acct = "account" in st and not st.get("account")   # 表单选了「新账号」：等它自己的新 key，先别归组
            errs = _station_errors(st)
            if errs:
                return h._json({"ok": False, "code": "station_invalid",
                                "text": i18n.t("api.settings_invalid", i18n.lang(), errs="; ".join(errs)), "errors": errs}, 400)
            st = dict(st)
            st.setdefault("enabled", True)
            st.setdefault("quota", {"mode": "off"})
            if isinstance(st.get("pi"), dict):
                # 密钥只从 data/secrets.json 来、地址只认 base_url：这两个老字段存下来只会误导
                st["pi"] = {k: v for k, v in st["pi"].items() if k not in ("api_key_env", "host")}
            with config._WRITE_LOCK:   # 读改写工位要原子：和同时来的改名 / 兼容开关自愈不互相覆盖
                cur = config.stations()
                off_duty = False
                items = [s for s in cur if s.get("id") != st["id"]]
                old = next((s for s in cur if s.get("id") == st["id"]), None)     # 已有的猫不挪位置
                try:
                    st = accounts.keep_or_leave(st, old)          # 选了账号就照账号填地址；地址改了就离开原账号
                except KeyError:
                    return h._json({"ok": False, "code": "account_unknown",
                                    "text": i18n.t("api.account_unknown", i18n.lang())}, 400)
                # 放回原来的位置：主首领是列表里第一个首领，改个样子不能把它挪到后面、让别的首领顶上来
                at = next((i for i, s in enumerate(cur) if s.get("id") == st["id"]), None)
                st = pi_catalog.keep_compat(old, st)          # 只改名字 / 样子：之前自动打开的兼容开关留着
                if old is not None and "label" not in st and old.get("label"):
                    st["label"] = old["label"]   # 改配置的表单不带显示名：改过的名字留着
                if old is not None and not st.get("project") and old.get("project"):
                    st["project"] = old["project"]   # 工位表单不带项目：绑好的项目留着
                if st.get("role") == "leader":
                    # 名字撞上打工猫就拒掉，不能把猫改成首领（接活方式对不上）
                    if old is not None and old.get("role") != "leader":
                        return h._json({"ok": False, "code": "name_taken",
                                        "text": i18n.t("api.err_name_taken", i18n.lang(), sid=st.get("id"))}, 400)
                    primary = config.leader_id()
                    if old is None and not add_leader and primary and primary != st["id"]:
                        # 上岗时给首领换了名字：换掉主首领，不是再多一个（多一个首领只走「再加一个首领」）
                        at = next(i for i, s in enumerate(items) if s.get("id") == primary)
                        items.pop(at)
                        config.set_secret(primary, None)
                        h.core.d.runners.pop(primary, None)
                    st["slot"] = config.LEADER_SLOT
                else:
                    # 工位只给上岗的：六个满了就存成没上岗（配置、账号、样子都留着）
                    given = str(st.get("slot") or "") or str((old or {}).get("slot") or "")
                    slot = given if given in config.SLOTS else config.next_slot(items)
                    if slot is None:
                        off_duty = True
                        st["enabled"] = False
                        st.pop("slot", None)
                    else:
                        st["slot"] = slot
                if at is None:
                    items.append(st)
                else:
                    items.insert(at, st)
                config.save_stations(items)
            # 重新打开一只猫：清掉它的歇着状态，排队的卡接着干
            if old is not None and not old.get("enabled", True) and st.get("enabled", True):
                h.core.d.clear_resting(st["id"])
                h.core.d.start_ready_queued()
            # 配置保存过了（哪怕只改了名字）：配置有问题的标记清掉，排队的卡用新配置开工
            if old is not None:
                h.core.d.release_config_bad(st["id"])
            if not new_acct:
                accounts.migrate()         # 离开账号的帮手按「地址 + key」重新归组
            if st.get("account"):
                accounts.resync(str(st["account"]))   # 在帮手表单上改了账号的额度设置：同账号的一起跟上
            h.core.d.drop_idle_runners()   # 丢掉没在跑进程的运行器：在跑的卡不能误伤
            out = {"ok": True, "station": config.station(st["id"]) or st, "stations": config.stations(),
                   "on_duty": bool((config.station(st["id"]) or st).get("enabled", True))}
            if off_duty:
                out["text"] = i18n.t("api.slots_full_saved", i18n.lang())
            return h._json(out)
        if u.path == "/api/accounts":                     # 新建 / 改账号：{id?, label, base_url, api, provider_id, quota, api_key?}
            lg = i18n.lang()
            try:
                out = accounts.upsert(body)
            except KeyError:
                return h._json({"ok": False, "code": "account_unknown", "text": i18n.t("api.account_unknown", lg)}, 404)
            except ValueError as e:
                return h._json({"ok": False, "code": "account_invalid",
                                "text": i18n.t("api.account_bad_" + str(e), lg)}, 400)
            for sid in out["users"]:                     # 换了 key / 地址：配置有问题的标记清掉，下一个任务用新的
                h.core.d.release_config_bad(sid)
            h.core.d.drop_idle_runners()
            h.core.d.store.event("account_saved", i18n.t("api.account_saved", lg, label=out["account"]["label"],
                                                         n=len(out["users"])))
            return h._json({"ok": True, "account": dict(out["account"], has_key=bool(accounts.key_of(out["account"]["id"])),
                                                    key_tail=accounts.key_tail(out["account"]["id"])),
                            "users": out["users"]})
        if u.path == "/api/accounts/check":                 # 按账号测连接：{id} 测已存的，或 {base_url, api, provider_id, api_key, model?} 测没存的
            lg = i18n.lang()
            try:
                out = accounts.check(body)
            except KeyError:
                return h._json({"ok": False, "code": "account_unknown", "text": i18n.t("api.account_unknown", lg)}, 404)
            return h._json(out)
        if u.path == "/api/accounts/delete":
            lg = i18n.lang()
            left = accounts.delete(str(body.get("id") or ""))
            if left:
                return h._json({"ok": False, "code": "account_in_use", "users": left,
                                "text": i18n.t("api.account_in_use", lg, who=i18n.t("list.sep", lg).join(left))}, 409)
            return h._json({"ok": True, "accounts": accounts.view()})
        if u.path == "/api/stations/label":   # 改显示名：id 不变，手上的卡、额度、密钥、连接地址都不动
            lg = i18n.lang()
            sid = str(body.get("id") or "")
            if config.station(sid) is None:
                return h._json({"ok": False, "code": "station_unknown",
                                "text": i18n.t("api.station_unknown", lg, sid=sid)}, 404)
            label = str(body.get("label") or "").strip()
            if len(label) > config.LABEL_MAX:
                return h._json({"ok": False, "code": "label_too_long",
                                "text": i18n.t("api.err_label_len", lg, n=config.LABEL_MAX)}, 400)
            with config._WRITE_LOCK:
                if label and any(s.get("id") != sid
                                 and label in (str(s.get("id") or ""), str(s.get("label") or "").strip())
                                 for s in config.stations()):
                    return h._json({"ok": False, "code": "label_taken",
                                    "text": i18n.t("api.err_label_taken", lg, label=label)}, 400)
                items = config.stations()
                for s in items:
                    if s.get("id") != sid:
                        continue
                    if label:
                        s["label"] = label
                    else:
                        s.pop("label", None)   # 空字符串 = 清掉，显示回 id
                config.save_stations(items)
            return h._json({"ok": True, "id": sid, "label": label})
        if u.path == "/api/stations/duty":                     # 上岗 / 下岗：启用 = 上工位，停用 = 下工位
            return _duty(h, body)
        if u.path == "/api/stations/copy":                     # 复制一只打工猫（工牌上的「复制」）
            sid = str(body.get("id") or "")
            src = config.station(sid)
            if src is None:
                return h._json({"ok": False, "code": "station_unknown",
                                "text": i18n.t("api.station_unknown", i18n.lang(), sid=sid)}, 404)
            if src.get("role") == "leader":
                return h._json({"ok": False, "code": "leader_no_copy",
                                "text": i18n.t("api.leader_no_copy", i18n.lang())}, 400)
            items = config.stations()
            slot = config.next_slot(items)
            on_duty = slot is not None       # 六个满了也照样复制：先存成没上岗
            lg = i18n.lang()
            new_id = _copy_name(str(src.get("id") or ""), items)
            st = {k: v for k, v in src.items() if k not in COPY_SKIP and k not in COPY_DECOR}
            # 复制出来的猫不共用原猫的工作目录：原目录是 git 仓库就在旁边建一个 worktree（分支 bx/<新工位>），
            # 建不了 / 没设目录 / 不是 git 仓库 → 新猫不设 cwd，派活时自动用 data/work/<新工位>，也不共用
            src_cwd = str(src.get("cwd") or "").strip()
            copy_note = ""
            if src_cwd and _is_git_repo(src_cwd):
                wt, why = _make_worktree(src_cwd, new_id)
                if wt:
                    st["cwd"], st["cwd_from"] = wt, src_cwd
                    copy_note = i18n.t("api.copy_note_wt", lg, path=wt, sid=new_id)
                else:
                    copy_note = i18n.t("api.copy_note_wt_fail", lg, why=why, sid=sid)
            elif src_cwd:
                copy_note = i18n.t("api.copy_note_nogit", lg, sid=sid)
            else:
                copy_note = i18n.t("api.copy_note_nodir", lg, sid=sid)
            st.update(id=new_id, role="member", enabled=bool(src.get("enabled", True)) and on_duty)
            if on_duty:
                st["slot"] = slot
            else:
                st.pop("slot", None)
            items.append(st)
            config.save_stations(items)
            key = config.get_secret(sid)                       # API key 一起给新工位
            if key:
                config.set_secret(new_id, key)
            if on_duty:
                h.core.d.store.event("station_copy", i18n.t("api.station_copied", lg, src=sid, dst=new_id, slot=slot,
                                                            note=copy_note), new_id)
                text = i18n.t("api.copied", lg, dst=new_id, slot=slot, note=copy_note)
            else:
                h.core.d.store.event("station_copy", i18n.t("api.station_copied_off", lg, src=sid, dst=new_id,
                                                            note=copy_note), new_id)
                text = i18n.t("api.copied_off", lg, dst=new_id, note=copy_note)
            return h._json({"ok": True, "station": st, "stations": config.stations(),
                            "on_duty": on_duty, "text": text})
        if u.path == "/api/stations/delete":
            sid = str(body.get("id") or "")
            d = h.core.d
            if config.station(sid) is None:
                return h._json({"ok": False, "code": "station_unknown",
                                "text": i18n.t("api.station_unknown", i18n.lang(), sid=sid)}, 404)
            busy = _running_cards(d, sid)
            if busy and not body.get("confirm"):
                t = busy[0]
                return h._json({"ok": False, "code": "busy", "task_id": t["id"], "title": t["title"],
                                   "text": i18n.t("api.busy_delete", i18n.lang(), sid=sid, title=t["title"])}, 409)
            # 先中断（进程、卡、事件、首领信箱），再删工位：中断时要问得出首领是谁
            hit = d.interrupt_station(sid, "worker_deleted")
            gone = next((s for s in config.stations() if s.get("id") == sid), {})
            items = [s for s in config.stations() if s.get("id") != sid]
            config.save_stations(items)
            config.set_secret(sid, None)                       # a deleted station takes its key with it
            d.clear_config_bad(sid)
            d.runners.pop(sid, None)
            d.retired.pop(sid, None)                            # 退休的运行器也一并扔掉
            # 复制出来的猫删掉时不删它的目录和分支（怕删掉没合的活），回执和事件里说清楚
            text = ""
            lg = i18n.lang()
            if gone.get("cwd_from"):
                text = i18n.t("api.keep_dir", lg, path=gone.get("cwd") or "", sid=sid)
                d.store.event("station_deleted", i18n.t("ev.station_deleted", lg, sid=sid, note=text))
            else:
                d.store.event("station_deleted", i18n.t("ev.station_deleted", lg, sid=sid, note=""))
            out = {"ok": True, "stations": items, "interrupted": hit}
            if text:
                out["text"] = text
            return h._json(out)
        if u.path == "/api/reset":                              # 重置所有
            if not body.get("confirm"):
                return h._json({"ok": False, "code": "need_confirm",
                                "text": i18n.t("api.need_confirm", i18n.lang())}, 400)
            d = h.core.d
            running = d.store.list_tasks(state="dispatched,running")
            if running and not body.get("force"):
                return h._json({"ok": False, "code": "busy", "running": len(running),
                                   "text": i18n.t("api.busy_reset", i18n.lang(), n=len(running))}, 409)
            from .. import reset as _reset
            return h._json(_reset.reset_all(d))
        if u.path == "/api/onboard/progress":                   # 上岗进度（§5）：合并更新
            if any(k in body for k in ("step", "played", "draft")):
                p = config.save_onboard_progress(body.get("step"), body.get("played"), body.get("draft"))
            else:
                p = config.onboard_progress()
            return h._json(dict(ok=True, **p))
        if u.path == "/api/secrets":                           # write-only: {"station": id, "api_key": "..."}; empty = remove
            sid = str(body.get("station") or "")
            if not sid or config.station(sid) is None:
                return h._json({"ok": False, "code": "station_unknown",
                                "text": i18n.t("api.station_unknown", i18n.lang(), sid=sid)}, 404)
            key = str(body.get("api_key") or "").strip()
            if "\n" in key or "\r" in key:
                return h._json({"ok": False, "code": "bad_key",
                                "text": i18n.t("api.bad_key", i18n.lang())}, 400)
            aid = str((config.station(sid) or {}).get("account") or "")
            config.set_secret(sid, key or None)
            accounts.migrate()                             # 新帮手的第一把 key：按「地址 + key」归进账号
            # 用账号的帮手换 key 就是换账号的 key：同账号的帮手一起清掉配置有问题的标记，下一个任务用新的
            for x in (accounts.users(aid) if aid and key else [sid]):
                h.core.d.release_config_bad(x)
            h.core.d.drop_idle_runners()                   # 手上有在跑进程的运行器留着（进程表在它手上）
            h.core.d.store.event("secret_set" if key else "secret_cleared",
                                 i18n.t("api.secret_set" if key else "api.secret_cleared", i18n.lang(), sid=sid), sid)
            return h._json({"ok": True, "station": sid, "has_key": bool(key)})
        if u.path == "/api/quota/check":                  # 现在查一次：同步查，结果存 kv，不带 key
            st = config.station(str(body.get("station") or ""))
            if st is None:
                return h._json({"ok": False, "code": "station_unknown",
                                "text": i18n.t("api.station_missing", i18n.lang())}, 404)
            return h._json(quota.localize(quota.check_station(st, h.core.d.store)))
        if u.path == "/api/providers/refresh":            # 更新服务商清单：要联网，先确认
            r = providers.refresh(bool(body.get("confirm")))
            if r.get("ok"):
                h.core.d.store.event("providers_refresh", i18n.t("api.providers_updated", i18n.lang(), text=r.get("text", "")))
            elif not r.get("needs_confirm"):
                h.core.d.store.event("providers_refresh", i18n.t("api.providers_failed", i18n.lang(), text=r.get("text", "")))
            return h._json(r)
        return h._json({"error": "not found"}, 404)
    except Exception as e:  # noqa: BLE001
        return h._json({"ok": False, "code": "error", "text": str(e)}, 500)


def _copy_view(t: dict) -> dict:
    """这张卡的盒子副本：分支、路径、还在不在。没开过副本 → 空。"""
    card = t.get("card") or {}
    if not card.get("worktree_by_box"):
        return {}
    path = str(card.get("cwd") or "")
    return {"branch": str(card.get("worktree_branch") or worktrees.branch(str(t.get("id") or ""))),
            "path": path, "exists": bool(path) and os.path.isdir(path)}


def _drop_copy(h, task_id: str):
    """删掉盒子给这张卡开的副本。任务还没收尾、不是盒子开的、或者目录已经没了 → 说清楚为什么。"""
    lg = i18n.lang()
    d = h.core.d
    t = d.store.get_task(task_id)
    if t is None:
        return h._json({"ok": False, "code": "not_found", "text": i18n.t("api.drop_copy_missing", lg)}, 404)
    if t.get("state") not in ("done", "cancelled"):
        return h._json({"ok": False, "code": "not_finished", "text": i18n.t("api.drop_copy_not_finished", lg)})
    card = t.get("card") or {}
    if not card.get("worktree_by_box"):
        return h._json({"ok": False, "code": "no_copy", "text": i18n.t("api.drop_copy_no_copy", lg)})
    path = str(card.get("cwd") or "")
    if not path or not os.path.isdir(path):
        return h._json({"ok": False, "code": "no_copy", "text": i18n.t("api.drop_copy_gone", lg)})
    worktrees.drop(card)
    d.store.event("worktree_dropped", i18n.t("ev.worktree_dropped", lg, path=path), "", task_id)
    return h._json({"ok": True, "text": i18n.t("api.drop_copy_done", lg, path=path)})


def _duty(h, body):
    """上岗 / 下岗：启用 = 上工位，停用 = 下工位。帮手可以配很多个，工位只有六个。"""
    lg = i18n.lang()
    sid = str(body.get("id") or "")
    st = config.station(sid)
    if st is None:
        return h._json({"ok": False, "code": "station_unknown",
                        "text": i18n.t("api.station_unknown", lg, sid=sid)}, 404)
    if st.get("role") == "leader":
        return h._json({"ok": False, "code": "not_member",
                        "text": i18n.t("api.duty_leader", lg)}, 400)
    if body.get("on"):
        return _duty_on(h, st, lg)
    return _duty_off(h, st, lg, str(body.get("when") or ""))


def _duty_on(h, st, lg):
    """上岗：有空工位就上岗；六个都满了说清楚现在谁闲着。"""
    d = h.core.d
    sid = str(st.get("id") or "")
    if st.get("enabled", True) and st.get("slot"):
        return h._json({"ok": True, "on_duty": True, "station": st, "stations": config.stations()})
    slot = config.next_slot(config.stations(), ignore_id=sid)
    if slot is None:
        idle = [b for b in d.board() if b.get("role") == "member" and b.get("word_code") == "idle"]
        names = i18n.t("list.sep", lg).join(str(b.get("slot") or b.get("id") or "") for b in idle)
        return h._json({"ok": False, "code": "slots_full", "idle": [b.get("id") for b in idle],
                        "text": i18n.t("api.duty_slots_full", lg, list=names)}, 409)
    new = config.set_duty(sid, True)
    d.store.event("duty_on", i18n.t("ev.duty_on", lg, sid=sid, slot=slot), sid)
    return h._json({"ok": True, "on_duty": True, "station": new, "stations": config.stations(),
                    "text": i18n.t("api.duty_on", lg, sid=sid, slot=slot)})


def _duty_off(h, st, lg, when):
    """下岗：手上没活直接下；有活看 when（now = 现在停，after = 做完手上这张再下）。"""
    d = h.core.d
    sid = str(st.get("id") or "")
    busy = _running_cards(d, sid)
    if busy and when not in ("now", "after"):
        t = busy[0]
        return h._json({"ok": False, "code": "busy", "task_id": t["id"], "title": t["title"],
                        "text": i18n.t("api.duty_busy", lg, sid=sid, title=t["title"])}, 409)
    if busy and when == "now":
        config.set_duty(sid, False)     # 先让出工位：排着的卡不会再自动开工
        d.interrupt_station(sid, "duty_off")      # 停进程、手上的卡记中断
        d.go_off_duty(sid)                         # 排着的退回、工位让出来
        return h._json({"ok": True, "on_duty": False, "station": config.station(sid),
                        "stations": config.stations(), "text": i18n.t("api.duty_off", lg, sid=sid)})
    if busy and when == "after":
        # 做完手上这张就下岗：排着的现在退回，不再给它新活
        config.mark_off_after(sid, True)
        d.return_queued_tasks(sid, i18n.t("ev.duty_off_why", lg, sid=sid))
        return h._json({"ok": True, "on_duty": True, "off_after": True, "station": config.station(sid),
                        "stations": config.stations(), "text": i18n.t("api.duty_off_after", lg, sid=sid)})
    d.go_off_duty(sid)
    return h._json({"ok": True, "on_duty": False, "station": config.station(sid),
                    "stations": config.stations(), "text": i18n.t("api.duty_off", lg, sid=sid)})
