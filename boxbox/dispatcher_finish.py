"""收尾：卡跑完了怎么记账。"""
from __future__ import annotations

import datetime as _dt
import json

from . import classify, delivery, exchange, fail_why, gates, i18n, pi_catalog, project_test, tasks, tmpdir, worktrees
from .dispatcher_const import (
    IFACE_RETRIES,
    IFACE_WHY,
    NET_RETRY_KEY,
    NOTE_FOLLOW_MAX,
    QUEUE_FRONT,
    RESUME_AT,
    RESUME_SESSION,
    WAIT_BUSY,
    WAIT_NETWORK,
    WAIT_REASON_KEY,
    WAIT_REST,
)
from .dispatcher_util import _every_min, _git_config_user_digest, _git_head, _hhmm, _mins_since, _who
from .runners import RunResult
from .store import ENDED_STATES, now_iso

# 编程助手十分钟内来过就算连着（超过就当没人会看到留言）
LEADER_ONLINE_MIN = 10


def leader_link(store, station_id: str) -> tuple[str, int]:
    """编程助手跟盒子的连接状态：online（刚来过）、never（从没连上过）、stale（很久没来）。
    返回 (状态, 断了多少小时)。"""
    row = (store.station_states() or {}).get(station_id) or {}
    first = str(row.get("first_seen") or "")
    last = str(row.get("last_seen") or "")
    if not first and not last:
        return "never", 0
    mins = _mins_since(last, default=-1.0) if last else -1.0
    if mins >= 0 and mins <= LEADER_ONLINE_MIN:
        return "online", 0
    return "stale", max(0, int(mins // 60)) if mins >= 0 else 0


def _json_obj(ev: dict) -> dict:
    try:
        data = json.loads(ev.get("json") or "{}")
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _note_text(notes: list, lg: str = "", source: bool = False) -> str:
    """每条留言前面写来源：谁、几点、关于哪张卡（没绑卡的不写「关于」）。"""
    if not source:
        return "\n".join(str(n.get("text") or "") for n in notes)
    out = []
    for n in notes:
        who = str(n.get("sender") or "")
        when = _hhmm(n.get("at"))
        tid = str(n.get("task_id") or "")
        body = str(n.get("text") or "")
        if tid:
            out.append(i18n.t("card.note.src", lg, who=who, time=when, tid=tid, text=body))
        else:
            out.append(i18n.t("card.note.src_plain", lg, who=who, time=when, text=body))
    return "\n".join(out)


class FinishMixin:
    def on_run_finished(self, run_id: str, res: RunResult) -> None:
        run = self.store.get_run(run_id)
        if run is None or run["ended"]:
            return
        t = self.store.get_task(run["task_id"])
        if t is not None and (res.exit != 0 or res.iface_error) and self._heal_compat(run_id, run, t, res):
            return
        if res.iface_error:
            self._close_run(run_id, res, task_failed=False)   # 接口连不上：不是交付也不是失败，先把运行收尾
            self._after_iface_error(run, t, res)
            self._quota_after_run(run["station"])
            self.start_ready_queued()
            return
        # Pi 猫没有盒子的工具，这一轮里看不到收件箱。正常退出、过质检之前，有新留言就接着同一段对话处理。
        if (res.exit == 0 and t is not None and t["state"] in ("dispatched", "running")
                and self._notes_pi(self.station(run["station"]))):
            if self._try_follow_notes(run, t, res):
                return
            self._park_leftover_notes(run, t)
        failed = res.exit != 0
        self._close_run(run_id, res, task_failed=failed and t is not None and t["state"] in ("dispatched", "running"))
        self._quota_after_run(run["station"])
        self.start_ready_queued()   # 这张卡结束（交付 / 失败）了：同服务商排队的下一张自动开工
        if t is None or failed:
            self._duty_off_after(run["station"])   # 说好「做完再下」的：这张收尾了就下岗
            return
        if t["state"] in ("dispatched", "running"):
            self._reset_rest_tries(run["station"])   # 干成了：歇着的退避次数清零
            self.store.update_task(t["id"], state="delivered", delivered_at=now_iso())
            self.store.event("delivered", i18n.t("ev.delivered", self.lang(), sid=run["station"],
                                                  suspect=i18n.t("ev.delivered.suspect", self.lang()) if res.status == "suspect" else ""),
                             run["station"], t["id"])
            self._after_delivered(t["id"])
    def _duty_off_after(self, station_id: str) -> None:
        """派活时说「做完再下」：这张卡一收尾就让这只猫下岗（工位让出来，排着的卡退回）。"""
        st = self.station(station_id)
        if not st or not st.get("off_after"):
            return
        self.go_off_duty(station_id)
    def _notes_pi(self, st: dict | None) -> bool:
        """Pi 一次性开工才由盒子代转留言。会话模式的猫自己会读收件箱。"""
        return bool(st) and st.get("client") == "pi" and st.get("runner") == "once"
    def note_receipt(self, receiver: str, lang: str, task_id: str = "", state: str = "", sender: str = "") -> str:
        """post 的回执：说清楚绑到哪张卡上、对方什么时候能看到，不说已经投递。"""
        if task_id and state in ENDED_STATES:
            return i18n.t("tool.posted_ended", lang, tid=task_id)
        st = self.station(receiver) or {}
        if (st.get("role") or "member") != "member":
            # 编程助手不领活：留言只有它下次调盒子时才看得到，回执得说实话
            kind, hours = leader_link(self.store, receiver)
            if kind == "online":
                return i18n.t("tool.posted_online", lang, sid=receiver)
            if kind == "never":
                return i18n.t("tool.posted_never", lang, sid=receiver, me=sender or receiver)
            return i18n.t("tool.posted_stale", lang, sid=receiver, hours=hours, me=sender or receiver)
        if task_id:
            if state in ("dispatched", "running") and self._notes_pi(st):
                return i18n.t("tool.posted_running", lang, sid=receiver, tid=task_id)
            return i18n.t("tool.posted_task", lang, sid=receiver, tid=task_id)
        if not self._notes_pi(st):
            return i18n.t("tool.posted_inbox", lang, sid=receiver)
        return i18n.t("tool.posted_next", lang, sid=receiver)
    def bind_note_task(self, sender: str, receiver: str, want: str = "") -> tuple[str, str]:
        """留言绑哪张卡：写明的就用写明的；没写就找收信人手上正在做、又是这个编程助手派的那张；
        再退一步找这两人之间最近的一张。返回 (卡号, 状态)。"""
        if want:
            t = self.store.get_task(want)
            if not t:
                return "", ""
            if t.get("assignee") != receiver:
                return "", "not_mine"
            return t["id"], str(t.get("state") or "")
        row = self.store.running_task_of(receiver, sender)
        if row:
            return row["id"], str(row.get("state") or "")
        row = self.store.recent_task_between(sender, receiver)
        if row:
            return row["id"], str(row.get("state") or "")
        return "", ""
    def post_note(self, sender: str, receiver: str, text: str, want: str = "") -> dict:
        """给帮手留话：绑到一张卡上（没写就自己挑），回执说清绑到哪张卡。
        绑到的卡已经收尾了：这条不记下，回执直说送不到。"""
        lg = self.lang_of(sender)
        if sender == receiver:
            return {"ok": False, "code": "self_note", "text": i18n.t("tool.posted_self", lg)}
        tid, state = self.bind_note_task(sender, receiver, want)
        if want and not tid:
            if state == "not_mine":
                return {"ok": False, "code": "not_mine",
                        "text": i18n.t("tool.task_not_receiver", lg, tid=want, sid=receiver)}
            return {"ok": False, "code": "no_task", "text": i18n.t("tool.no_task", lg)}
        if tid and state in ENDED_STATES:
            return {"ok": False, "code": "task_ended", "text": self.note_receipt(receiver, lg, tid, state, sender)}
        self.store.post_message(sender, receiver, text, tid or None)
        self.store.event("post", i18n.t("ev.post", lg, by=sender, to=receiver), sender, data={"to": receiver})
        receipt = self.note_receipt(receiver, lg, tid, state, sender)
        hint = self._dup_note_hint(sender, text)
        if hint:
            receipt += " " + hint
        return {"ok": True, "text": receipt}
    def _dup_note_hint(self, sender: str, text: str) -> str:
        """同一句话在一天里发给好几个帮手：提醒记成项目规矩。"""
        if not text.strip():
            return ""
        st = self.station(sender) or {}
        if (st.get("role") or "member") != "leader":
            return ""
        since = (_dt.datetime.now().astimezone() - _dt.timedelta(hours=24)).isoformat(timespec="seconds")
        rows = self.store.notes_like(sender, text, since)
        if len({str(r.get("receiver") or "") for r in rows}) < 2:
            return ""
        return i18n.t("tool.posted_dup", self.lang_of(sender))
    def _splice_pending_notes(self, st: dict, prompt: str, task_id: str = "", dispatcher: str = "") -> tuple[str, list]:
        """闲着的留言拼到说明末尾：只拼这张卡该看的（绑在它上面的、没绑卡又是这个派活人留的）。
        先不标已读：进程没拉起来就还留在收件箱里。"""
        notes = self.store.task_notes(st["id"], task_id, dispatcher)
        if not notes:
            return prompt, []
        lg = self.lang_of(st["id"])
        extra = i18n.t("card.notes.pending", lg, text=_note_text(notes, lg, source=True))
        return prompt + "\n\n" + extra, notes
    def _note_follow_count(self, t: dict) -> int:
        rnd = int(t.get("round") or 1)
        n = 0
        for ev in self.store.events_by_kind(t["id"], "note_follow"):
            if int(_json_obj(ev).get("round") or 0) == rnd:
                n += 1
        return n
    def _try_follow_notes(self, run: dict, t: dict, res: RunResult) -> bool:
        """有未读留言就用 --continue 接着跑。同一轮、不加轮数。接不上（到了次数 / 没有留言）返回 False。
        这一轮的运行已经收掉时返回 True，调用方不要再按交回记账。"""
        if self._note_follow_count(t) >= NOTE_FOLLOW_MAX:
            return False
        notes = self.store.task_notes(run["station"], t["id"], str(t.get("dispatcher") or ""),
                                     since=str(run.get("started") or ""))
        if not notes:
            return False
        st = self.station(run["station"])
        runner = self.runner_for(st) if st else None
        if runner is None:
            return False
        card = dict(t.get("card") or {})
        # 只这一次接着上次的对话：不写回卡，打回重派仍是新开一段
        card[RESUME_SESSION] = self._session_dir_of(run)
        prompt = i18n.t("card.notes.follow", self.lang_of(st["id"]), text=_note_text(notes))
        self._close_run(run["run_id"], res, task_failed=False)
        self._quota_after_run(run["station"])
        out = self._launch(st, runner, t["id"], card, attempt=int(t.get("round") or 1), prompt=prompt, take_notes=False)
        fresh = self.store.get_task(t["id"]) or {}
        if fresh.get("state") in ("dispatched", "running") and out.get("code") == "delivered":
            self.store.mark_messages_read([n["id"] for n in notes])
            self.store.event("note_follow", i18n.t("ev.note_follow", self.lang(), n=len(notes)),
                             run["station"], t["id"], data={"round": int(t.get("round") or 1), "n": len(notes)})
            return True
        self.start_ready_queued()
        return True
    def _park_leftover_notes(self, run: dict, t: dict) -> None:
        """这一轮已经接满两次：剩下的留言不再跟，交回时在待办里告诉首领。"""
        if self._note_follow_count(t) < NOTE_FOLLOW_MAX:
            return
        notes = self.store.task_notes(run["station"], t["id"], str(t.get("dispatcher") or ""),
                                     since=str(run.get("started") or ""))
        if not notes:
            return
        texts = [str(n.get("text") or "") for n in notes]
        self.store.mark_messages_read([n["id"] for n in notes])
        self.store.event("notes_left", i18n.t("todo.notes_left", self.lang(), n=len(notes)),
                         run["station"], t["id"], data={"n": len(notes), "texts": texts})
    def _notes_left_reason(self, task_id: str, lg: str) -> str:
        rows = self.store.events_by_kind(task_id, "notes_left")
        if not rows:
            return ""
        data = _json_obj(rows[-1])
        n = int(data.get("n") or 0)
        if n <= 0:
            return ""
        reason = i18n.t("todo.notes_left", lg, n=n)
        texts = [str(x) for x in (data.get("texts") or []) if str(x).strip()]
        if texts:
            reason = reason + "\n" + "\n".join(texts)
        return reason
    def _heal_compat(self, run_id: str, run: dict, t: dict, res: RunResult) -> bool:
        """服务商回话里写明这个模型要哪个兼容开关（比如要自适应思考）：记进工位设置，这张卡马上照新设置重跑。
        同一个开关只改一次——改过了还报一样的错，就照常记失败。"""
        if t["state"] not in ("dispatched", "running"):
            return False
        label = pi_catalog.apply_heal(run["station"], "%s\n%s" % (res.error or "", res.iface_error or ""))
        if not label:
            return False
        lg = self.lang()
        self._close_run(run_id, res, task_failed=False)
        card = dict(t["card"])
        card[WAIT_REASON_KEY] = WAIT_BUSY
        card.pop("returned_reason", None)
        if (res.n_tools or 0) > 0:                   # 干到一半才被拦：接着那段对话做
            card[RESUME_SESSION] = self._session_dir_of(run)
            card[RESUME_AT] = _hhmm(run.get("last_activity") or run.get("started") or "")
            card[IFACE_WHY] = i18n.t(label, lg)
        tasks.write_card(t["id"], card)
        self.store.update_task(t["id"], state="queued", returned_reason=None, card_json=json.dumps(card, ensure_ascii=False))
        self.store.event("compat_fixed", i18n.t("ev.compat_fixed", lg, sid=run["station"], what=i18n.t(label, lg)),
                         run["station"], t["id"])
        self.start_ready_queued()
        return True
    def _after_iface_error(self, run: dict, t: dict | None, res: RunResult) -> None:
        """模型接口连不上了（Pi 自重试失败 / 网络服务端类报错，以退出码 0 结束）：不算交回、不跑质检、不记 failed。
        额度用完 / 被限流 / 服务端出错 / 连不上 → 这只猫歇着，核心自动判、自动解除；
        卡排队等它回来（到点自动开工），接口连不上的那种复用 探测（_network_wait / network_retry_s）。
        这一轮一个工具都没调 → 卡回排队（同一张卡最多自动重来 3 次，超过进 interrupted 等首领处置）；
        调过工具（干到一半断的）→ 卡也回排队：记下这一轮的对话目录，猫歇完回来接着做（--continue 续那段对话）。"""
        if t is None:
            return
        lg = self.lang()
        err = str(res.iface_error or "")
        masked = classify.mask(err) or i18n.t("ack.iface_masked", lg)
        kind = classify.classify(err)
        reason = {"quota": "quota", "busy": "busy"}.get(kind)
        if kind == "unreachable":
            reason = "server" if classify.server_error(err) else "network"
        if reason:
            self.rest_after_error(run["station"], err, reason)      # 这只猫歇着
        if (res.n_tools or 0) > 0:
            self._iface_resume(run, t, masked, reason)     # 干到一半断的：卡回排队，猫回来接着做
            return
        if reason in ("quota", "busy", "server"):
            # 额度用完 / 被限流 / 服务端出错：卡排队等它回来（核心到点自己恢复）
            rest = self.rest_of(run["station"]) or {}
            card = dict(t["card"])
            card[WAIT_REASON_KEY] = WAIT_REST
            card.pop(NET_RETRY_KEY, None)
            card.pop("returned_reason", None)
            tasks.write_card(t["id"], card)
            self.store.update_task(t["id"], state="queued", returned_reason=None, card_json=json.dumps(card, ensure_ascii=False))
            self.store.event("queued", i18n.t("ev.queued_rest", lg, why=i18n.t("rest.reason." + reason, lg), masked=masked,
                                              sid=run["station"], when=self.rest_when(rest.get("hint") or "", lg)),
                             run["station"], t["id"])
            return
        why = i18n.t("ack.iface_down", lg, masked=masked)
        tries = int((t.get("card") or {}).get(NET_RETRY_KEY) or 0) + 1
        card = dict(t["card"])
        if tries > IFACE_RETRIES:
            card.pop(NET_RETRY_KEY, None)
            tasks.write_card(t["id"], card)
            self.store.update_task(t["id"], state="interrupted", card_json=json.dumps(card, ensure_ascii=False), returned_reason=why)
            self.store.event("interrupted", i18n.t("ev.interrupted_iface", lg, sid=run["station"], n=IFACE_RETRIES),
                             run["station"], t["id"])
            return
        card[NET_RETRY_KEY] = tries
        card[WAIT_REASON_KEY] = WAIT_NETWORK
        card.pop("returned_reason", None)
        tasks.write_card(t["id"], card)
        self.store.update_task(t["id"], state="queued", returned_reason=None, card_json=json.dumps(card, ensure_ascii=False))
        self.store.event("queued", i18n.t("ev.queued_retry", lg, why=why, tries=tries, total=IFACE_RETRIES),
                         run["station"], t["id"])
    def _iface_resume(self, run: dict, t: dict, masked: str, reason: str | None) -> None:
        """接口报错断在半路（这一轮调过工具）的卡：不记「中断」，卡回排队等猫回来接着做。
        卡上记好这一轮的对话目录（resume_session）和被打断的时间，猫回来时用 --continue 续那段对话；
        同一张卡因为接口报错自动续跑最多 IFACE_RETRIES 次，超过才记「中断」交给首领定。"""
        lg = self.lang()
        card = dict(t.get("card") or {})
        tries = int(card.get(NET_RETRY_KEY) or 0) + 1
        if tries > IFACE_RETRIES:
            card.pop(NET_RETRY_KEY, None)
            tasks.write_card(t["id"], card)
            why = i18n.t("ack.iface_repeat", lg, n=tries)
            self.store.update_task(t["id"], state="interrupted", card_json=json.dumps(card, ensure_ascii=False),
                                   returned_reason=why)
            self.store.event("interrupted", i18n.t("ev.interrupted_iface2", lg, sid=run["station"], n=tries),
                             run["station"], t["id"])
            return
        at = _hhmm(run.get("last_activity") or run.get("started") or "")
        card[NET_RETRY_KEY] = tries
        card[RESUME_SESSION] = self._session_dir_of(run)
        card[RESUME_AT] = at
        card[IFACE_WHY] = masked
        card[WAIT_REASON_KEY] = WAIT_NETWORK if reason in (None, "network") else WAIT_REST
        card.pop("returned_reason", None)
        tasks.write_card(t["id"], card)
        self.store.update_task(t["id"], state="queued", returned_reason=None, card_json=json.dumps(card, ensure_ascii=False))
        self.store.event("queued", i18n.t("ev.queued_resume", lg,
                                           why=i18n.t("rest.reason." + (reason or "network"), lg), masked=masked,
                                           sid=run["station"], at=at or i18n.t("ev.just_now", lg),
                                           tries=tries, total=IFACE_RETRIES),
                         run["station"], t["id"])
    def _close_run(self, run_id: str, res: RunResult, task_failed: bool) -> None:
        run = self.store.get_run(run_id)
        if run is None or run.get("status") == "cancelled":
            return                                 # 撤掉已经收成 cancelled，后到的收尾不能再改成失败
        rng = run.get("commit_range")
        if rng and rng.endswith(".."):
            head = _git_head(run.get("worktree"))
            rng = rng + (head or "")
        self.store.update_run(run_id, ended=now_iso(), exit=res.exit, status=res.status, commits=res.commits, dirty=res.dirty,
                              commit_range=rng,
                              tokens_json=json.dumps(res.tokens) if res.tokens else None, error=res.error or None,
                              split_json=json.dumps(res.split, ensure_ascii=False) if res.split else None)
        if res.tokens and res.tokens.get("source"):
            from . import tokens as _tok
            _tok.record(self.store, run, res.tokens)
        self.handles.pop(run_id, None)
        self.run_owners.pop(run_id, None)
        self.store.station_touch(run["station"], state="idle", task_id=None, since=now_iso())
        self._warn_git_config(run_id, run)
        self._note_guard_blocks(run)
        if task_failed:
            # 密钥不对 / 模型 id 不存在不会自己好：工位退出可派名单，待办写明是配置问题。
            # 其余：调过工具的写清断在哪；一个工具都没调的照旧（有错误信息用它，没有就写被结束、退出码多少）
            lg = self.lang()
            raw = str(res.error or "").strip()
            if self._config_failure(res):
                quote = self.config_quote(raw)
                why = i18n.t("todo.config_bad", lg, sid=run["station"],
                             why=quote or i18n.t("ack.config_no_why", lg))
                self.mark_config_bad(run["station"], raw)
                text, data = why, {"config": True}
            else:
                task = self.store.get_task(run["task_id"]) or {}
                built = fail_why.for_failure(run, res, task.get("card") or {}, lg, run["station"])
                if built is None:
                    why = raw or i18n.t("ack.proc_killed", lg, exit=res.exit)
                    text = i18n.t("ev.failed", lg, sid=run["station"], exit=res.exit,
                                  err=i18n.t("ev.failed.err", lg, err=res.error) if res.error else "")
                    data = None
                else:
                    why, text, data = built["reason"], built["event"], built["data"]
            self.store.update_task(run["task_id"], state="failed", returned_reason=why)
            self.store.event("failed", text, run["station"], run["task_id"], data=data)
        self._maybe_write_idle(run["station"], run["task_id"])
    def _warn_git_config(self, run_id: str, run: dict) -> None:
        """开工时记下的仓库 git 配置里 [user] 一节的摘要和现在不一样 → 记一条事件，
        交付单「需要谁做什么」里带提醒。
        只比身份那一节：分支、远端那些节开副本、切分支就会变，跟这事无关。
        没记过（不是 git 仓库 / 老卡）、配置文件现在读不到 → 都不做。"""
        try:
            path, was = (tasks.card_dir(run["task_id"]) / ("gitcfg-%s.txt" % run_id)).read_text(
                encoding="utf-8").splitlines()[:2]
        except (OSError, ValueError):
            return
        if not was.startswith("user:"):
            return          # 老版本记的是整份文件的摘要，比不了：宁可不报，也不误报
        now = _git_config_user_digest(path)
        if now is not None and now != was:
            self.store.event("git_config_changed", i18n.t("delivery.gitcfg", self.lang(), path=path),
                             run["station"], run["task_id"], data={"path": path})
    def _note_guard_blocks(self, run: dict) -> None:
        """护栏拦下的命令：一条一条记成事件，交付单里列出来（用户要知道盒子替它拦了什么）。"""
        try:
            lines = tasks.guard_log_path(run["task_id"], run["run_id"]).read_text(encoding="utf-8").splitlines()
        except OSError:
            return
        lg = self.lang()
        for line in lines:
            line = line.strip()
            if not line:
                continue
            try:
                data = json.loads(line)
            except ValueError:
                continue
            if not isinstance(data, dict):
                continue
            kind = str(data.get("kind") or "")
            cmd = classify.mask(str(data.get("command") or ""))[:160]
            what = i18n.t("guard.kind." + kind, lg) if kind else ""
            self.store.event("guard_blocked", i18n.t("ev.guard_blocked", lg, what=what, cmd=cmd),
                             run["station"], run["task_id"], data={"kind": kind, "command": cmd})

    def _quota_after_run(self, station_id: str) -> None:
        """工位设了「每轮跑完查一次」→ 起线程查余量，不阻塞收尾。坏了不影响派活。"""
        try:
            from . import quota
            quota.after_run(self.store, station_id)
        except Exception:  # noqa: BLE001 - 查余量绝不能带崩核心
            pass
    def _maybe_write_idle(self, station_id: str, task_id: str | None = None) -> None:
        """文件档（onboard v0.2 §6）：这个工位的卡进入 delivered / failed / cancelled / done / blocked
        且没别的卡在排队 → 交换文件改写「没活：下次 HH:MM 再来」。已经是我活就不再写。"""
        st = self.station(station_id)
        if not exchange.is_file_mode(st):
            return
        t = self.store.get_task(task_id) if task_id else None
        if t and t["state"] in ("queued", "dispatched", "running"):
            return                       # 这张卡还活着，不能盖掉
        if any(x["assignee"] == station_id for x in self.store.list_tasks(state="queued")):
            return                       # 还有别的卡在排队，current.md 留最新那张
        try:
            cur = exchange.current_path(station_id).read_text(encoding="utf-8")
        except OSError:
            cur = ""
        if exchange.read_marker(cur):     # 现在是一张卡 → 改写我活；已经是我活就不重复写
            exchange.write_current(self.store, station_id,
                                    exchange.render_idle(exchange.next_hhmm(_every_min(st)), self.lang_of(station_id)))
    def _after_delivered(self, task_id: str) -> None:
        """delivered → 项目测试（代码卡 + 项目登记了命令）→ gates → review per the card.

        项目测试要跑好几分钟，不能在交回的这个线程里跑（看门狗线程也在这儿跑）：排进后台队列，
        跑完由 _project_test_done 接回原来的流程。"""
        t = self.store.get_task(task_id)
        if t is None:
            return
        if project_test.enqueue(self, task_id):
            return          # 排队去了：跑完再回来
        self._deliver_review(task_id)

    def resume_delivered(self) -> int:
        """上次退出时停在「交回了、在等项目测试 / 自动检查」的卡（队列只在内存里）：重新走一遍交回后的流程。"""
        ids = [t["id"] for t in self.store.list_tasks(state="delivered", limit=1000)]
        for tid in ids:
            try:
                self._after_delivered(tid)
            except Exception:  # noqa: BLE001 - 一张卡接不上不能挡着别的卡
                pass
        return len(ids)

    def _project_test_done(self, task_id: str, res: dict) -> None:
        """项目测试跑完了：过了照原流程往下走（自动检查、验收），不过自动退回给帮手。

        回到原流程前拿调度器的锁，并重新读一遍卡的状态：等的时候被撤掉 / 打回了就什么都不做。
        自动检查可能跑好几分钟，不占着调度锁（不然别的卡派不出去）。"""
        with self.lock:
            t = self.store.get_task(task_id)
            if t is None or t["state"] != "delivered":
                return      # 等的时候被撤掉 / 打回了：什么都不做
            if int(t.get("round") or 1) != int(res.get("round") or 1):
                return      # 这一轮已经翻篇了：结果不算数
        lg = self.lang()
        cmd = str(res.get("cmd") or "")
        if res.get("status") == "pass":
            self._deliver_review(task_id)   # 自己再读一遍卡的状态：中间被撤掉就不往下走
            return
        reason = i18n.t("ack.project_test_timeout" if res.get("status") == "timeout"
                         else "ack.project_test_fail", lg, cmd=cmd, code=res.get("exit"))
        out = [str(x) for x in (res.get("output") or [])][-20:]
        if out:
            reason += "\n" + "\n".join(out)
        with self.lock:
            t = self.store.get_task(task_id)
            if t is None or t["state"] != "delivered":
                return      # 这中间被撤掉 / 打回了：什么都不做
            self.store.event("project_test_fail", i18n.t("ev.project_test_fail", lg, cmd=cmd),
                             t["assignee"], task_id)
            self._return_task(t, reason, by=i18n.t("ack.project_test_by", lg))

    def _deliver_review(self, task_id: str) -> None:
        """delivered → gates (free, §3.1.1) → review per the card. Any failed gate auto-returns without the leader."""
        t = self.store.get_task(task_id)
        if t is None or t["state"] != "delivered":
            return      # 等自动检查的时候卡被撤掉 / 打回了：什么都不做
        card = t.get("card") or {}
        lg = self.lang()
        results = self._run_gates(t)
        review_md = tasks.card_dir(task_id) / "review.md"
        if results:
            try:
                review_md.write_text(gates.render_review_md(results, lg) + "\n", encoding="utf-8")
            except OSError:
                pass
            failed = [r for r in results if not r.ok]
            if failed:
                reason = i18n.t("ack.gates_fail", lg, list="; ".join("%s (%s)" % (r.check, r.reason) for r in failed))
                self.store.event("gates_fail", i18n.t("ev.gates_fail", lg, ok=len(results) - len(failed), total=len(results)),
                                 t["assignee"], task_id)
                self._return_task(t, reason, by=i18n.t("ack.gates_by", lg))
                return
            self.store.event("gates_ok", i18n.t("ev.gates_ok", lg, ok=len(results), total=len(results)), t["assignee"], task_id)
        review = str(card.get("acceptance", {}).get("review", "leader"))
        handoff = delivery.sheet(self.store, task_id, lg)
        if review == "none":
            self.store.update_task(task_id, state="accepted")
            self._on_accept(task_id, handoff)
        else:
            self.store.update_task(task_id, state="reviewing")
            text = i18n.t("ev.reviewing", lg, who=t["dispatcher"] if review == "leader" else review)
            if card.get("worktree_by_box"):
                # 盒子开的副本：交回时告诉编程助手分支在哪，合不合由它定（分支改不了名时真名记在卡上）
                text += "\n" + i18n.t("delivery.worktree", lg, branch=str(card.get("worktree_branch")
                                                                        or worktrees.branch(task_id)),
                                      path=str(card.get("cwd") or ""))
            self.store.event("reviewing", text + "\n\n" + handoff, t["assignee"], task_id,
                             data={"who": "user" if review == "user" else "leader", "delivery": handoff})   # 首页按 who=user 筛
        self._maybe_write_idle(t["assignee"], task_id)   # 文件档：交付后交换文件改写我活（质检打回重排的话上面已重写新卡，这里会跳过）
        self._duty_off_after(t["assignee"])   # 说好「做完再下」的：交回了就下岗
    def _run_gates(self, t: dict) -> list:
        card = t.get("card") or {}
        if not (card.get("acceptance") or {}).get("gates"):
            return []
        base = None
        for r in self.store.runs_for_task(t["id"]):
            rng = r.get("commit_range") or ""
            if ".." in rng:
                base = rng.split("..", 1)[0] or None  # earliest run's base = where this card started
                break
        try:
            return gates.run_gates(card, card.get("cwd") or "", base_commit=base, lang=self.lang())
        except Exception as e:  # noqa: BLE001 - gates must never take the core down
            return [gates.GateResult("gates", False, i18n.t("ack.gates_broken", self.lang(), why=e))]
    def _return_task(self, t: dict, note: str, by: str, force: bool = False) -> dict:
        """Round+1 redispatch with the reason written into the card (§3.1.2 rule 5); stops at max_rounds unless force."""
        task_id = t["id"]
        lg = self.lang()
        if self.station(t["assignee"]) is None:
            # 工位已经没了（删猫 / 重置）：没法原路重派，卡留在原状态，首领给别的工位派一张新的
            return self._ack("station_unknown", i18n.t("ack.gone_station2", lg, sid=t["assignee"]),
                             task_id=task_id, state=t["state"])
        card = dict(t["card"])
        max_rounds = int((card.get("acceptance") or {}).get("max_rounds") or 2)
        if int(t["round"]) >= max_rounds and not force:
            # 到了上限不再自动开工，但这次的说明要写进卡：之后重派读的是卡，不是上一轮留下的旧话
            card["returned_reason"] = note or ""
            tasks.write_card(task_id, card)
            self.store.update_task(task_id, state="returned", returned_reason=note or "",
                                   card_json=json.dumps(card, ensure_ascii=False))
            self.store.event("review", i18n.t("ev.review_max", lg, by=_who(by, lg), n=max_rounds, note=note or ""), by, task_id,
                              data={"verdict": "return_max", "to": t["assignee"], "round": max_rounds, "landed": "pending"})
            return self._ack("ok", i18n.t("ack.returned_max", lg), state="returned")
        card["round"] = int(t["round"]) + 1
        card["returned_reason"] = note or ""
        card.pop(NET_RETRY_KEY, None)   # 首领发起新一轮：接口断的自动重试计数重新数
        tasks.write_card(task_id, card)
        self.store.update_task(task_id, state="dispatched", round=card["round"], returned_reason=note, card_json=json.dumps(card, ensure_ascii=False))
        st = self.station(t["assignee"])
        runner = self.runner_for(st) if st else None
        if runner is None:
            self._note_return(by, task_id, t["assignee"], card["round"], note, "redispatched")
            return self._ack("no_runner", i18n.t("ack.returned_no_runner", lg, sid=t["assignee"]), state="dispatched")
        # 打回重派和接着做同一套开工检查：猫忙或歇着就排队，不另起进程
        out = self._launch_resume(st, runner, task_id, card, attempt=card["round"])
        if out.get("queued"):
            saved = dict((self.store.get_task(task_id) or {}).get("card") or {})
            if saved.get(WAIT_REASON_KEY) in (WAIT_BUSY, WAIT_REST):
                saved[QUEUE_FRONT] = True
                tasks.write_card(task_id, saved)
                self.store.update_task(task_id, card_json=json.dumps(saved, ensure_ascii=False))
                out["text"] = self._returned_queue_text(st["id"], task_id)
        fresh = self.store.get_task(task_id) or {}
        # 开工结果出来再记：猫忙或接口不通时卡是排队，不能假设一定已经开工
        landed = "queued" if fresh.get("state") == "queued" else "redispatched"
        self._note_return(by, task_id, t["assignee"], card["round"], note, landed)
        return out
    def _note_return(self, by: str, task_id: str, assignee: str, rnd: int, note: str, landed: str) -> None:
        """打回事件记下落地（已重派 / 已排队）。写在开工或排队之后，给首领的摘要才能按真实状态说。"""
        lg = self.lang()
        self.store.event("review", i18n.t("ev.review_round", lg, by=_who(by, lg), n=rnd, note=note or ""), by, task_id,
                         data={"verdict": "return", "to": assignee, "round": rnd, "landed": landed})
    def _returned_queue_text(self, station_id: str, task_id: str) -> str:
        """打回没马上开工：回执写排在谁后面，不说已送达。"""
        lg = self.lang()
        ahead = [row["id"] for row in self.store.list_tasks(state="dispatched,running")
                 if row["assignee"] == station_id and row["id"] != task_id]
        if ahead:
            return i18n.t("ack.returned_queued", lg, ahead=i18n.t("card.list_sep", lg).join(ahead))
        return i18n.t("ack.returned_wait", lg, sid=station_id)
    def _on_accept(self, task_id: str, handoff: str = "") -> None:
        t = self.store.get_task(task_id)
        oa = (t.get("card") or {}).get("on_accept") or {"action": "none"}
        # M1: only 'none'; move/channel arrive in M3
        self.store.update_task(task_id, state="done", done_at=now_iso())
        self.store.event("done", i18n.t("ev.done", self.lang(),
                                        oa=i18n.t("ev.done_oa", self.lang(), a=oa.get("action")) if oa.get("action", "none") != "none" else ""),
                         t["assignee"], task_id, data={"delivery": handoff} if handoff else None)
        tmpdir.remove_card(task_id)          # 验收通过：这张卡的临时目录没用了，马上清
        worktrees.release(self.store, task_id, t.get("card") or {}, t.get("assignee") or "")
