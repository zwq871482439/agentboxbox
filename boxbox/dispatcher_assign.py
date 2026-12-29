"""派卡：派活、开工、排队等谁。"""
from __future__ import annotations

import datetime as _dt
import json
import os
import posixpath
import time

from . import config, exchange, gates, i18n, pi_config, projects, repomap, scenes, tasks, tmpdir, worktrees
from . import feedback as _feedback
from .dispatcher_const import (
    CONFLICT_STATES,
    IFACE_WHY,
    QUEUE_FRONT,
    RESUME_AT,
    RESUME_SESSION,
    WAIT_BUSY,
    WAIT_CONFIG,
    WAIT_LEGACY,
    WAIT_NETWORK,
    WAIT_REASON_KEY,
    WAIT_REST,
)
from .dispatcher_rest import CONFIG_NO_GIT_BASH
from .dispatcher_util import _default_workdir, _git_config_snapshot, _git_head, _git_repo_info, _prepare_resume, _st_lang
from .runners import RunResult
from .runners import pi as pi_runner
from .store import now_iso


class AssignMixin:
    def assign(self, station_id: str, card: dict, by: str) -> dict:
        self.touch_leader(by)
        lg = self.lang()
        self.start_ready_queued()   # 先把排队里能开工的开起来（比如核心重启后 nobody 触发）
        st = self.station(station_id)
        if st is None:
            return self._ack("station_unknown", i18n.t("ack.station_unknown", lg, sid=station_id))
        if st.get("role") != "member":
            return self._ack("not_member", i18n.t("ack.not_member", lg, sid=station_id))
        if not st.get("enabled", True) or st.get("off_after"):
            # 没上岗的帮手不接活：回话里说清现在谁在岗
            return self._ack("station_disabled", i18n.t("ack.station_disabled", lg, sid=station_id,
                                                        list=config.on_duty_text(lg)), exit=14)
        errs = tasks.validate_card(card, lg) + gates.validate_gates(card, lang=lg)
        if errs:
            return self._ack("card_incomplete", i18n.t("ack.card_incomplete", lg, errs="; ".join(errs)), errors=errs)
        # 卡上自己写了工作目录、而这个目录不在：直接拒收说清楚，别等开工失败后报成「工位不通」
        card_cwd = str((card or {}).get("cwd") or "").strip()
        if card_cwd and not os.path.isdir(card_cwd):
            return self._ack("bad_cwd", i18n.t("ack.bad_cwd", lg, cwd=card_cwd))
        # 还没绑项目的编程助手第一次派带 cwd 的卡：把项目绑上，之后这个项目的规矩和测试命令自动带上
        self._bind_project(by, card_cwd)
        # 撞车检查在锁里也要问这张卡的仓库信息：先在锁外问好，看板和看门狗不用陪等 git
        _git_repo_info(card_cwd)
        # 代码卡 + 绑了项目的编程助手：进锁之前先用临时名开好副本（git 要几秒，别让别的派活和撤卡
        # 陪等）。卡号要在锁里才取得到，取到再把副本改成正式名（两条改名命令，很快）
        wt, wt_fail = worktrees.prepare(by, card, bool(card_cwd))
        # 这张卡属于哪个项目记在卡上：盒子开的副本收掉以后按路径就认不出来了，任务页还要按项目筛
        proj = projects.leader_project(by) if wt else (projects.for_path(card_cwd) if card_cwd else None)
        # 仓库地图同理：起 git、读文件可能要几秒，锁外先算好（副本内容和路径叫什么无关，按临时路径画就行）
        repo_map_text: str | None = None
        if bool(config.settings().get("repo_map", False)) and (card.get("expected_output") or {}).get("kind") == "code":
            try:
                repo_map_text = repomap.build(wt["temp"] if wt else card.get("cwd") or st.get("cwd")
                                              or str(_default_workdir(station_id)))
            except Exception:
                repo_map_text = ""
        with self.lock:
            dup = self._find_open(station_id, tasks.normalize_title(card))
            if dup:
                if wt:
                    worktrees.discard(wt)
                return self._ack("already_running", i18n.t("ack.already_running", lg, sid=station_id, title=dup["title"],
                                                             state=dup["state"], at=dup["created_at"][11:16]),
                                 task_id=dup["id"], state=dup["state"])
            runner = self.runner_for(st)
            if runner is None:
                if wt:
                    worktrees.discard(wt)
                return self._ack("no_runner", i18n.t("ack.no_runner", lg, sid=station_id,
                                                     client=st.get("client"), runner=st.get("runner")))
            task_id = self.store.next_task_id()
            card = dict(card)
            card.update(id=task_id, assignee=station_id, created_by=by, dispatcher=card.get("dispatcher") or by,
                        created_at=now_iso(), round=int(card.get("round") or 1), state="dispatched")
            if proj:
                card["project_id"] = proj["id"]
            wt_warn = ""
            if wt:
                # 取到卡号了：副本改成正式名、路径写回卡，撞车检查、有提交检查、规矩、测试命令全按副本走
                wt_warn = worktrees.adopt(wt, task_id, card)
            elif wt_fail:
                wt_warn = wt_fail
            if not card.get("cwd"):
                # 卡上没写就用工位登记的；工位也没登记就给一个默认目录 data/work/<工位>（工作目录不该逼用户填）
                card["cwd"] = st.get("cwd") or str(_default_workdir(station_id))
            card.setdefault("title", tasks.normalize_title(card))
            card["ponytail"] = config.settings().get("ponytail", "full")
            card["search_tools"] = bool(config.settings().get("search_tools", False))
            card["member_feedback"] = bool(config.settings().get("member_feedback", False))
            card["repo_map"] = bool(config.settings().get("repo_map", False))
            # 定时任务工位（文件档）：先算交换文件里这张卡的长度，超了就不派（不写任何东西，也没建卡；刚开的副本顺手收掉）
            prompt = self._member_prompt(st, task_id, card, repo_map_text)
            if runner.mode == "scheduled":
                text = exchange.render_card(task_id, int(card["round"]), card.get("cwd") or "",
                                            tasks.card_dir(task_id) / "report.md", prompt,
                                            self.lang_of(station_id))
                if len(text) > exchange.PROMPT_MAX_CHARS:
                    worktrees.retract(self.store, task_id, card, station_id)
                    return self._ack("card_incomplete", i18n.t("ack.card_too_long", lg, n=len(text),
                                                               max=exchange.PROMPT_MAX_CHARS))
            path = tasks.write_card(task_id, card)
            self.store.insert_task({
                "id": task_id, "title": card["title"], "kind": card["expected_output"]["kind"], "assignee": station_id,
                "state": "dispatched", "round": card["round"], "parent": card.get("parent"), "created_by": by,
                "dispatcher": card["dispatcher"], "created_at": card["created_at"], "updated_at": card["created_at"],
                "acceptance_json": json.dumps(card.get("acceptance"), ensure_ascii=False),
                "card_json": json.dumps(card, ensure_ascii=False), "card_path": str(path)})
            self.store.event("assign", i18n.t("ev.assign", lg, by=by, sid=station_id, title=card["title"]), station_id, task_id)
            scenes.note_assign(self.store, task_id, station_id, card.get("goal"))   # 同一个 goal 10 分钟内 ≥ 2 张 → 站会
            # 撞车提醒（不拦）：两边都写了 files 才比路径；没写的、或同一个仓库里都要提交，另外说一声
            warnings = self._conflict_warnings(task_id, card)
            if wt_warn:
                warnings.append(wt_warn)
            warn = self._project_warning(by, card.get("cwd") or "")
            if warn:
                warnings.append(warn)
            # 这只猫在歇着（额度用完 / 被限流 / 接口连不上 / 服务端出错）：卡排队等它回来
            if not self._rest_ok_to_start(st):
                text = self.queue_text({"assignee": station_id, "card": {}})
                card[WAIT_REASON_KEY] = self._rest_wait_key(station_id)
                tasks.write_card(task_id, card)
                self.store.update_task(task_id, state="queued", card_json=json.dumps(card, ensure_ascii=False))
                self.store.event("queued", text, station_id, task_id)
                if warnings:
                    self.store.event("assign_warning", i18n.t("card.list_sep", lg).join(warnings), station_id, task_id)
                return self._ack("queued", text, task_id=task_id, queued=True, **({"warnings": warnings} if warnings else {}))
            # 一只猫同一时间只跑一张卡：它手上已经有在跑的卡 → 这张卡照建，排队等它干完
            if getattr(runner, "mode", "") != "scheduled" and self._busy_wait(station_id, exclude=task_id):
                text = i18n.t("board.queue.busy", lg, sid=station_id)
                card[WAIT_REASON_KEY] = WAIT_BUSY
                tasks.write_card(task_id, card)
                self.store.update_task(task_id, state="queued", card_json=json.dumps(card, ensure_ascii=False))
                self.store.event("queued", text, station_id, task_id)
                if warnings:
                    self.store.event("assign_warning", i18n.t("card.list_sep", lg).join(warnings), station_id, task_id)
                return self._ack("queued", text, task_id=task_id, queued=True, **({"warnings": warnings} if warnings else {}))
        if warnings:
            self.store.event("assign_warning", i18n.t("card.list_sep", lg).join(warnings), station_id, task_id)
        out = self._launch(st, runner, task_id, card, attempt=1, prompt=prompt)
        if warnings:
            out["warnings"] = warnings
        return out
    def _bind_project(self, by: str, cwd: str) -> None:
        """编程助手还没绑项目、这次派的卡写了 cwd：自动绑到这个 cwd 的项目。"""
        if not by or not cwd:
            return
        st = config.station(by)
        if st is None or st.get("role") != "leader" or st.get("project"):
            return
        proj = projects.ensure(cwd)
        if proj:
            projects.bind_station(by, proj["id"])

    def _project_warning(self, by: str, cwd: str) -> str:
        """这张卡不在这个编程助手管的项目里：提醒一句，不拦。没写 cwd、用盒子默认目录的卡不算。"""
        proj = projects.leader_project(by)
        if proj is None or not cwd:
            return ""
        data = os.path.normcase(os.path.abspath(str(config.DATA)))
        if os.path.normcase(os.path.abspath(cwd)).startswith(data):
            return ""
        other = projects.for_path(cwd)
        if other is not None and other.get("id") == proj.get("id"):
            return ""
        return i18n.t("ev.warn_outside_project", self.lang(), root=proj.get("root") or "")

    @staticmethod
    def _member_prompt(st: dict, task_id: str, card: dict, repo_map_text: str | None = None) -> str:
        """给打工猫的说明：卡的内容 + 反馈 + （被打断过就）接着做。语言跟这个工位走。"""
        report_path = tasks.card_dir(task_id) / "report.md"
        lang = _st_lang(st)
        text = tasks.render(tasks.localized("member", lang), station=st["id"], role="member", task_id=task_id,
                            card=json.dumps(card, ensure_ascii=False, indent=1), cwd=card.get("cwd") or "",
                            report_path=str(report_path), returned_reason=card.get("returned_reason") or "",
                            round=card.get("round", 1), tools="report", board="",
                            tmp_dir=str(tmpdir.card_tmp(task_id)))
        mode = card.get("ponytail") or config.settings().get("ponytail", "full")
        if (card.get("expected_output") or {}).get("kind") == "code" and mode != "off":
            rules = (tasks.PKG_TEMPLATES / "ponytail.md").read_text(encoding="utf-8").rstrip()
            marker, level = ("This card", "Level: ") if lang == "en" else ("本张卡", "当前档位：")
            addition = "\n%s%s\n%s\n\n%s\n" % (level, mode, rules, marker)
            text = text.replace("\n%s\n" % marker, addition, 1)
        text += _feedback.block(st["id"], lang)
        if card.get(RESUME_SESSION):
            lg = _st_lang(st)
            at = card.get(RESUME_AT) or i18n.t("card.resume.at", lg)
            if card.get(IFACE_WHY):
                # 上次是被模型接口打断的：告诉猫为什么断的、让它先看一眼自己写了一半的东西
                text += "\n\n" + i18n.t("card.resume.interface", lg, at=at, why=card.get(IFACE_WHY))
            else:
                # 接着做：告诉猫上次被打断了，工作目录里的东西可能是它写了一半的
                text += "\n\n" + i18n.t("card.resume.interrupted", lg, at=at)
        if card.get("repo_map") and (card.get("expected_output") or {}).get("kind") == "code":
            m = repo_map_text
            if m is None:
                # 地图生成自己也不许把派活搞砸：缓存和解析都在 repomap 里兜着，这里再兜一层
                try:
                    m = repomap.build(card.get("cwd") or "")
                except Exception:
                    m = ""
            if m:
                text += "\n\n## 仓库地图（自动生成，可能不全）\n" + m + "\n"
        # 项目规矩现查：改了规矩，排队的卡开工时也用新的
        proj = projects.for_path(card.get("cwd") or "")
        if proj:
            rules = list(proj.get("rules") or [])
            if rules:
                text += "\n\n## " + i18n.t("card.project.rules_title", lang) + "\n"
                text += "\n".join("- " + str(r) for r in rules) + "\n"
            if proj.get("test_cmd"):
                text += "\n\n" + i18n.t("card.project.test_cmd", lang, cmd=proj["test_cmd"])
            if card.get("worktree_by_box") and proj.get("prep_cmd"):
                # 准备命令不在盒子里跑（会让派活等几分钟），猫在副本里自己跑；用联接共用主检出的依赖，收副本时会把它删掉
                text += "\n\n" + i18n.t("card.project.prep_cmd", lang, cmd=proj["prep_cmd"])
        return text
    def _network_wait(self, st: dict, task_id: str) -> dict | None:
        """Pi 工位开工前先探一次接口地址（连不上就不开工，排队等接口）：
    连不上不记失败，卡排队等接口，排队标记 WAIT_NETWORK，watchdog 会隔 network_retry_s 秒再探、通了自动开工。
    assign / 打回重派 / resolve redispatch / 排队自动开工都走 _launch，所以都在这里拦。
    连不上时返回 queued 回执（那句就是给用户看的原因），通着返回 None。"""
        pi = st.get("pi") or {}
        if not pi.get("base_url"):
            return None                       # 没写接口地址：不探，按原流程走
        probe = pi_config.api_probe(pi)
        if probe.ok:
            return None
        card = dict((self.store.get_task(task_id) or {}).get("card") or {})
        lg = self.lang()
        text = i18n.t("ev.queued_network", lg, sid=st["id"], stage=pi_config.host_port(pi)[0],
                      why=i18n.t("probe.why." + (probe.stage or "connect"), lg), ms=probe.ms)
        card[WAIT_REASON_KEY] = WAIT_NETWORK
        tasks.write_card(task_id, card)
        self.store.update_task(task_id, state="queued", returned_reason=None, card_json=json.dumps(card, ensure_ascii=False))
        self.store.event("queued", text, st["id"], task_id,
                         data={"probe_ms": probe.ms, "probe_stage": probe.stage, "probe_addr": probe.addr})
        # 接口连不上 = 这只猫歇着；等接口探通或者到点自己回来
        interval = float(config.settings().get("network_retry_s", 120))
        back_at = (_dt.datetime.now().astimezone() + _dt.timedelta(seconds=interval)).isoformat(timespec="seconds")
        self.mark_resting(st["id"], "network", back_at=back_at, hint="", why=i18n.t("rest.reason.network", lg))
        return self._ack("queued", text, task_id=task_id, queued=True)
    def _hold_for_config(self, st: dict, task_id: str, card: dict) -> dict:
        """配置有问题就先别开工：再开一次还是同样的报错。卡先排队，等配置保存了再开。"""
        entry = self.config_of(st["id"]) or {}
        lg = self.lang()
        why = entry.get("why") or i18n.t("ack.config_no_why", lg)
        text = i18n.t("ack.config_hold", lg, sid=st["id"], why=why)
        card = dict(card)
        card[WAIT_REASON_KEY] = WAIT_CONFIG
        tasks.write_card(task_id, card)
        self.store.update_task(task_id, state="queued", card_json=json.dumps(card, ensure_ascii=False))
        self.store.event("queued", text, st["id"], task_id)
        return self._ack("queued", text, task_id=task_id, state="queued", queued=True)
    def _launch(self, st: dict, runner, task_id: str, card: dict, attempt: int, prompt: str | None = None,
                take_notes: bool = True) -> dict:
        if self.config_of(st["id"]):
            return self._hold_for_config(st, task_id, card)
        if st.get("client") == "pi":
            wait = self._network_wait(st, task_id)     # 接口连不上：不启动，排队等接口
            if wait is not None:
                return wait
        if getattr(runner, "mode", "") == "once" and pi_runner.IS_WIN and not pi_runner._git_bash_dir():
            # Windows 上找不到 Git Bash：Pi 根本起不来，不是这张卡的问题 → 标配置问题，
            # 卡排队；装好 git 后看门狗每拍自愈，不用重存设置
            self.mark_config_bad(st["id"], i18n.t("runner.no_git_bash", self.lang_of(st["id"]), sid=st["id"]),
                                 reason=CONFIG_NO_GIT_BASH)
            return self._hold_for_config(st, task_id, card)
        run_id = "%s-r%d" % (task_id, attempt)
        if self.store.get_run(run_id) is not None:   # 接口断了重跑同一轮：run_id 唯一，后面加 .2 .3 …
            n = 2
            while self.store.get_run("%s.%d" % (run_id, n)) is not None:
                n += 1
            run_id = "%s.%d" % (run_id, n)
        d = tasks.card_dir(task_id)
        report_path = d / "report.md"
        prompt = prompt if prompt is not None else self._member_prompt(st, task_id, card)
        pending: list = []
        if take_notes and self._notes_pi(st):
            # 闲着时的留言等到这张卡真开工再拼上；排队、接口还没通的时候不标已读
            disp = str((self.store.get_task(task_id) or {}).get("dispatcher") or "")
            prompt, pending = self._splice_pending_notes(st, prompt, task_id, disp)
        (d / "prompt.txt").write_text(prompt, encoding="utf-8")
        log_path = d / ("run-%d.log" % attempt)
        base = _git_head(card.get("cwd"))
        snap = _git_config_snapshot(card.get("cwd"))
        if snap is not None:
            # 帮手要是自己改了这份配置（写 user.name / user.email），用户之后的提交会全署帮手的名：开工记摘要，收尾比对提醒
            (d / ("gitcfg-%s.txt" % run_id)).write_text(snap[0] + "\n" + snap[1] + "\n", encoding="utf-8")
        lg = self.lang()
        try:
            handle = runner.start(task_id, run_id, card, prompt, log_path)
        except Exception as e:  # noqa: BLE001 - surface launcher failure as unreachable
            text = i18n.t("ack.unreachable", lg, sid=st["id"], why=e)
            self.store.update_task(task_id, state="failed", returned_reason=text)   # 拦下的原因写进卡
            self.store.event("unreachable", i18n.t("ev.unreachable", lg, sid=st["id"], why=e), st["id"], task_id)
            return self._ack("unreachable", text, task_id=task_id)
        if pending:
            self.store.mark_messages_read([n["id"] for n in pending])   # 进程起来了才算猫看到
        self.handles[run_id] = handle
        self.run_owners[run_id] = runner      # 记住是哪个运行器起的，配置改了也找得到进程
        scheduled = runner.mode == "scheduled"
        self.store.insert_run({"run_id": run_id, "task_id": task_id, "station": st["id"], "runner": runner.mode, "attempt": attempt,
                               "worktree": card.get("cwd"), "commit_range": (base + "..") if base else None,
                               "pid": handle.pid, "session_id": handle.session_id,
                               "session_dir": (handle.extra or {}).get("session_dir"),   # 中断后靠它接着做
                               "started": now_iso(), "status": "queued" if scheduled else "running", "log_path": str(log_path)})
        self.store.station_touch(st["id"], runner=runner.mode, state="queued" if scheduled else "dispatched",
                                 task_id=task_id, since=now_iso())
        if scheduled:
            # 定时任务工位不起进程：卡排着队，任务单写进交换文件，定时任务来读这个文件领活
            self.store.update_task(task_id, state="queued")
            rnd = int(card.get("round") or 1)
            # 上一轮留下的 DONE / report.md 会让看门狗把这一轮也记成交过：删掉 DONE，旧回报归档
            (d / "DONE").unlink(missing_ok=True)
            if report_path.is_file():
                arc = d / "exchange" / ("round-%d-report.md" % max(rnd - 1, 1))
                arc.parent.mkdir(parents=True, exist_ok=True)
                report_path.replace(arc)
            exchange.write_current(self.store, st["id"],
                                   exchange.render_card(task_id, rnd, card.get("cwd") or "", report_path, prompt,
                                                        self.lang_of(st["id"])),
                                   task_id=task_id, round=rnd)
            self.store.event("wrote_card", i18n.t("ev.wrote_card", lg, sid=st["id"]), st["id"], task_id)
            self.store.event("queued", i18n.t("ev.queued_sched", lg, sid=st["id"]), st["id"], task_id)
            return self._ack("queued", i18n.t("ack.queued_sched", lg, sid=st["id"], tid=task_id),
                             task_id=task_id, run_id=run_id, queued=True)
        lim = float(config.settings().get("ack_timeout_s", 30))
        t0 = time.time()
        while time.time() - t0 < lim:
            if runner.delivered(handle):
                self.store.event("delivered_receipt", i18n.t("ev.started", lg, sid=st["id"], sec=round(time.time() - t0, 1)),
                                 st["id"], task_id)
                return self._ack("delivered", i18n.t("ack.delivered", lg, sid=st["id"], tid=task_id),
                                 task_id=task_id, run_id=run_id, delivered=True)
            hb = runner.heartbeat(handle)
            if hb.finished:
                break
            time.sleep(0.5)
        # never came up within the window: finish the run, mark failed, no retry
        res = runner.finish(handle) if runner.heartbeat(handle).finished else RunResult(exit=12, status="fail", error="no receipt in %ds" % lim)
        self._close_run(run_id, res, task_failed=True)
        text = i18n.t("ack.unreachable_timeout", lg, sid=st["id"], lim=lim)
        self.store.update_task(task_id, returned_reason=text)   # 给用户看的原因写进卡（_close_run 写的是进程那头的说法）
        return self._ack("unreachable", text, task_id=task_id, exit=res.exit)
    def _find_open(self, station_id: str, title: str) -> dict | None:
        for t in self.store.list_tasks(state="queued,dispatched,running"):
            if t["assignee"] == station_id and tasks.normalize_title({"title": t["title"]}) == title:
                return t
        return None
    @staticmethod
    def _norm_cwd(cwd) -> str:
        return os.path.normcase(os.path.normpath(os.path.abspath(str(cwd or "").strip())))
    @staticmethod
    def _raw_files(card) -> list[str]:
        files = (card or {}).get("files") or []
        return [str(x).strip() for x in files if isinstance(x, str) and str(x).strip()]
    @staticmethod
    def _abs_file(cwd, rel: str) -> str:
        """相对这张卡自己的 cwd 解成绝对路径：两张卡 cwd 不同，也可能指向同一个文件。
        / 和 \\ 当一样；Windows 上 normcase 不分大小写。"""
        s = str(rel or "").strip().replace("\\", "/")
        while s.startswith("./"):
            s = s[2:]
        native = s.replace("/", os.sep)
        if not os.path.isabs(native):
            native = os.path.join(str(cwd or ""), native)
        return os.path.normcase(os.path.normpath(os.path.abspath(native)))
    @staticmethod
    def _show_file(rel: str) -> str:
        """提醒里写回首领看的那条路径：斜杠统一，去掉 ./ 和结尾的 /。"""
        s = str(rel or "").strip().replace("\\", "/")
        while s.startswith("./"):
            s = s[2:]
        if s not in ("", "/"):
            s = s.rstrip("/")
        return s
    def _is_dir_entry(self, cwd, rel: str) -> bool:
        """这条 files 是目录吗：写法带斜杠结尾，或按这张卡的 cwd 解开在磁盘上是个目录。"""
        s = str(rel or "").strip()
        if s.endswith("/") or s.endswith("\\"):
            return True
        return os.path.isdir(self._abs_file(cwd, s))
    @staticmethod
    def _wants_commit(card) -> bool:
        gates = ((card or {}).get("acceptance") or {}).get("gates") or []
        if not isinstance(gates, list):
            return False
        return any(isinstance(g, dict) and str(g.get("check") or "") == "commits" for g in gates)
    @staticmethod
    def _git_workdir(cwd) -> bool:
        """这个 cwd 本身是不是仓库（含 worktree 的 .git 文件）。子目录不算：并行提交的风险在同一个工作树。"""
        return os.path.exists(os.path.join(str(cwd or ""), ".git"))
    @staticmethod
    def _repo_file_key(repo, rel: str) -> str:
        """文件在仓库里的位置（相对仓库根）：同一个仓库的两张卡按它比。"""
        _common, top, prefix = repo
        s = str(rel or "").strip().replace("\\", "/")
        while s.startswith("./"):
            s = s[2:]
        joined = posixpath.normpath(prefix + s) if s else posixpath.normpath(prefix or ".")
        if joined.startswith(".."):
            # 指到仓库外面去了，只能按绝对路径比
            return os.path.normcase(os.path.normpath(os.path.abspath(os.path.join(top, s.replace("/", os.sep)))))
        return os.path.normcase(joined)
    def _file_keys(self, raw, cwd, repo) -> list[tuple[str, str, str]]:
        """每个文件三样：首领写的样子、绝对路径、仓库里的位置（不在仓库里就空）。"""
        out: list[tuple[str, str, str]] = []
        for f in raw:
            out.append((f, self._abs_file(cwd, f), self._repo_file_key(repo, f) if repo else ""))
        return out
    def _file_hits(self, new_raw, new_cwd, new_repo, old_raw, old_cwd, old_repo) -> list[str]:
        """两边都写了 files 时，撞上的路径（按首领写的样子，去重）。
        只有两边都写了同一个具体文件才算撞：撞在目录上不算（一个写 tests/、一个写 tests/x.py 能一起干）。
        同一个 git 仓库（两个 worktree 也算）按仓库里的位置比，否则按各自 cwd 解开的绝对路径比。"""
        new_keys = self._file_keys(new_raw, new_cwd, new_repo)
        old_keys = self._file_keys(old_raw, old_cwd, old_repo)
        same_repo = bool(new_repo and old_repo and new_repo[0] == old_repo[0])
        hits: list[str] = []
        seen: set[str] = set()
        for nf, na, nr in new_keys:
            if self._is_dir_entry(new_cwd, nf):
                continue
            for of, oa, orp in old_keys:
                if self._is_dir_entry(old_cwd, of):
                    continue
                if na != oa and not (same_repo and nr and orp and nr == orp):
                    continue
                for label in (nf, of):
                    show = self._show_file(label)
                    key = os.path.normcase(show)
                    if show and key not in seen:
                        seen.add(key)
                        hits.append(show)
        return hits
    def _conflict_warnings(self, new_task_id: str, card: dict) -> list[str]:
        """和还开着的卡比 files：有交集才提醒，并写出撞上的路径。
        两张卡在同一个 git 仓库里（两个 worktree 也算）就按仓库里的位置比，否则按 cwd 比。
        cwd 一样但有一边没写 files：提醒补上，否则查不了撞没撞。
        同一个 git 工作目录里两张都要提交：另外提醒。不拦派卡。"""
        lg = self.lang()
        new_cwd = card.get("cwd") or ""
        new_cwd_key = self._norm_cwd(new_cwd)
        new_raw = self._raw_files(card)
        repos: dict[str, tuple | None] = {}

        def repo_of(cwd) -> tuple | None:
            if cwd not in repos:
                repos[cwd] = _git_repo_info(cwd)
            return repos[cwd]
        new_repo = repo_of(new_cwd)
        warns: list[str] = []
        noted_this = False
        for t in self.store.list_tasks(state=CONFLICT_STATES):
            if t["id"] == new_task_id:
                continue
            oc = t.get("card") or {}
            doing = "%s (%s %s)" % (t["id"], t["assignee"], i18n.t("ev.doing." + t["state"], lg))
            old_raw = self._raw_files(oc)
            old_cwd = oc.get("cwd") or ""
            old_repo = repo_of(old_cwd)
            same_cwd = bool(new_cwd_key) and self._norm_cwd(old_cwd) == new_cwd_key
            if new_raw and old_raw:
                hits = self._file_hits(new_raw, new_cwd, new_repo, old_raw, old_cwd, old_repo)
                if hits:
                    joined = i18n.t("gate.list_sep", lg).join(hits)
                    w = i18n.t("ev.warn_same_files", lg, doing=doing, files=joined)
                    if w not in warns:
                        warns.append(w)
            elif same_cwd:
                # 有一边没写 files 就比不了路径；这张卡只说一次，对面每张说自己
                if not new_raw and not noted_this:
                    warns.append(i18n.t("ev.warn_files_missing", lg, who=i18n.t("ev.warn_files_this", lg)))
                    noted_this = True
                if not old_raw:
                    w = i18n.t("ev.warn_files_missing", lg, who=doing)
                    if w not in warns:
                        warns.append(w)
            if same_cwd and self._wants_commit(card) and self._wants_commit(oc) and self._git_workdir(card.get("cwd")):
                w = i18n.t("ev.warn_same_commits", lg, doing=doing, cwd=card.get("cwd") or "")
                if w not in warns:
                    warns.append(w)
        return warns
    def _busy_wait(self, station_id: str, exclude: str | None = None) -> bool:
        """这只猫手上是不是已经有一张在跑的卡（dispatched / running）？（一只猫同一时间只跑一张卡）
        是 → 这张新卡要排队（wait_reason=busy），等它手上那张结束再开工。"""
        for t in self.store.list_tasks(state="dispatched,running"):
            if t["id"] == exclude:
                continue
            if t["assignee"] == station_id:
                return True
        return False
    def start_ready_queued(self) -> int:
        """排队卡自动开工：等这只猫腾出手的（wait_reason=busy）、等猫歇完回来的（wait_reason=rest），
        还有老版本留下的排队原因——都当普通排队卡处理，猫闲着就开工。
        打回过的卡排在新卡前面，其余按卡号先来后到。返回开了几张。"""
        if self._closing:
            return 0
        started = []
        with self.lock:
            waiting = sorted((t for t in self.store.list_tasks(state="queued")
                              if (t.get("card") or {}).get(WAIT_REASON_KEY) in
                              (WAIT_BUSY, WAIT_REST, WAIT_LEGACY, WAIT_CONFIG)),
                             key=lambda t: (0 if (t.get("card") or {}).get(QUEUE_FRONT) else 1, t["id"]))
            if not waiting:
                return 0
            busy: set[str] = set()
            for t in self.store.list_tasks(state="dispatched,running"):
                busy.add(t["assignee"])          # 这只猫手上已经有一张在跑
            for t in waiting:
                st = self.station(t["assignee"])
                if st is None or not st.get("enabled", True) or st.get("off_after"):
                    continue
                runner = self.runner_for(st)
                if runner is None or runner.mode == "scheduled":
                    continue
                if t["assignee"] in busy:        # 这只猫还在忙：跳过，等它干完手上那张
                    continue
                if self.rest_of(t["assignee"]):   # 这只猫还在歇着：等它回来再说
                    continue
                if self.config_of(t["assignee"]):  # 配置还没改：再开还是同样的报错
                    continue
                card = dict(t["card"])
                card.pop(WAIT_REASON_KEY, None)
                card.pop(QUEUE_FRONT, None)          # 插队标记用过即弃，别跟着卡进下一轮
                card, _can = _prepare_resume(card)   # 对话记录没了就别接着聊，从头开始
                tasks.write_card(t["id"], card)
                self.store.update_task(t["id"], state="dispatched", round=int(t["round"] or 1),
                                       card_json=json.dumps(card, ensure_ascii=False))
                busy.add(t["assignee"])
                wait = (t.get("card") or {}).get(WAIT_REASON_KEY)
                if wait == WAIT_CONFIG:
                    kind = "config"
                elif wait == WAIT_BUSY:
                    kind = "busy"
                elif wait == WAIT_REST:
                    kind = "rest"
                else:
                    kind = "idle"
                started.append((st, runner, t, card, kind))
        lg = self.lang()
        for st, runner, t, card, kind in started:
            if kind == "busy":
                why = i18n.t("ev.start_why.busy", lg, sid=st["id"])
            elif kind == "rest":
                why = i18n.t("ev.start_why.back", lg, sid=st["id"])   # 歇着的猫到点回来，接着干排队的卡
            elif kind == "config":
                why = i18n.t("ev.start_why.config", lg, sid=st["id"])
            else:
                why = i18n.t("ev.start_why.free", lg, sid=st["id"])
            self.store.event("start", i18n.t("ev.start", lg, sid=st["id"], title=card.get("title") or t["id"], why=why),
                             st["id"], t["id"])
            try:
                self._launch(st, runner, t["id"], card, attempt=int(t["round"] or 1))
            except Exception as e:  # noqa: BLE001 - 自动开工坏了不能带崩触发它的那一路
                why = i18n.t("ack.start_failed", lg, sid=st["id"], why=e)
                self.store.update_task(t["id"], state="failed", returned_reason=why)   # 原因写进卡
                self.store.event("failed", why, st["id"], t["id"])
            if st["id"] in self._just_back:   # 猫回来了，接着干这张
                self._back_event(st["id"], t["id"])
        return len(started)
    def retry_network_queued(self, force: bool = False) -> int:
        """等接口的排队卡：隔 network_retry_s 秒重探一次工位接口，通了转成交给普通排队开工。
        同一工位一轮只探一次；接口通了就开工。返回这一轮开工的张数。"""
        if self._closing:
            return 0
        now = time.time()
        interval = float(config.settings().get("network_retry_s", 120))
        with self.lock:
            waiting = sorted((t for t in self.store.list_tasks(state="queued")
                              if (t.get("card") or {}).get(WAIT_REASON_KEY) == WAIT_NETWORK), key=lambda t: t["id"])
            if not waiting:
                self._net_retry_at = {}
                return 0
            stations: dict[str, list[dict]] = {}
            for t in waiting:
                stations.setdefault(t["assignee"], []).append(t)
            probes = {}
            for sid in sorted(stations):
                if self.config_of(sid):          # 配置错了：探通接口也开不了工
                    continue
                if not force and now < self._net_retry_at.get(sid, 0):
                    continue
                st = self.station(sid)
                if st is None or not st.get("enabled", True):
                    continue
                probes[sid] = st.get("pi") or {}
        host_ok = {}
        reachable = {}
        for sid, pi in probes.items():
            host = pi_config.host_port(pi)[0]
            if host not in host_ok:
                host_ok[host] = pi_config.api_probe(pi).ok   # 慢探测不能占着调度锁
            reachable[sid] = host_ok[host]
        with self.lock:
            due = []
            for sid in probes:
                if reachable[sid]:
                    due.extend(stations[sid])
                    self.clear_resting(sid)        # 接口通了：猫回来了
                else:
                    self._net_retry_at[sid] = now + interval   # 还不通：下一轮再探（同步存，重启不丢）
                    # 还是连不上：猫继续歇着（状态词不变）
                    # now 是 time.time() 的秒数：先换成带时区的时间再写（之前直接 .isoformat，断网时看门狗每拍报错）
                    back = _dt.datetime.fromtimestamp(now + interval).astimezone().isoformat(timespec="seconds")
                    self.mark_resting(sid, "network", back_at=back,
                                      hint="", why=i18n.t("rest.reason.network", self.lang()))
            if not due:
                return 0
            for t in due:
                card = dict(t["card"])
                card[WAIT_REASON_KEY] = WAIT_REST
                tasks.write_card(t["id"], card)
                self.store.update_task(t["id"], card_json=json.dumps(card, ensure_ascii=False))
            for sid in {t["assignee"] for t in due}:
                self._net_retry_at.pop(sid, None)
        return self.start_ready_queued()
    def _scheduled_handle(self, run: dict):
        """(runner, handle) for an open scheduled run; adopts from the runs row after a core restart."""
        if run.get("runner") != "scheduled" or run["ended"] is not None:
            return None
        st = self.station(run["station"])
        runner = self.runner_for(st) if st else None
        if runner is None or runner.mode != "scheduled":
            return None
        handle = self.handles.get(run["run_id"])
        if handle is None:
            handle = runner.adopt(run)
            self.handles[run["run_id"]] = handle
        return runner, handle
