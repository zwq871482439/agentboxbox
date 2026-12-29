/* 帮手页的抽屉（点工牌打开）。依赖 stations.js（公共工具都在 window.BXST 里）。
   帮手：此刻在干什么（3 秒问一次）+ 用哪个账号、哪个模型 + 今天；底下 上岗 / 下岗、复制一个、删除。
   编程助手：管的项目、规矩、测试命令、准备命令、连接；底下删除。点头像换样子，点名字改名。 */
(function () {
  var NS = window.BXST;
  var $ = NS.$, esc = NS.esc, api = NS.api, post = NS.post, T = NS.T, fmtDT = NS.fmtDT;
  var liveTimer = null, curId = null;

  function sec(title, inner) { return '<div class="dsec"><h3>' + esc(title) + "</h3>" + inner + "</div>"; }
  function stopLive() { if (liveTimer) { clearInterval(liveTimer); liveTimer = null; } }
  function actText(a) {
    var label = { read: T("st.actRead"), edit: T("st.actEdit"), bash: T("st.actBash"), think: T("st.actThink") }[a.kind] || a.kind;
    return label + (a.target ? "：" + a.target : "");
  }
  function refreshLive() {
    if (!curId) { return; }
    api("/api/stations/live?id=" + encodeURIComponent(curId)).then(function (d) {
      if (!d || !curId) { return; }
      var line = $("#d-now");
      if (line) { line.textContent = (d.status_line || "").trim() || T("st.nowIdle"); }
      var list = $("#d-acts");
      if (list) {
        var acts = (d.actions || []).slice(-5).reverse();
        list.innerHTML = acts.length ? acts.map(function (a) {
          return '<li><span class="ts">' + esc(fmtDT(a.at)) + "</span>" + esc(actText(a)) + "</li>";
        }).join("") : "<li>" + esc(T("st.noActs")) + "</li>";
      }
    }).catch(function () {});
  }
  function foot(btns) {
    $("#d-foot").innerHTML = btns.map(function (b) {
      return b === "|" ? '<span class="sp"></span>' : '<button class="mbtn' + (b.danger ? " danger" : "") + '" type="button" data-foot="' +
        b.act + '">' + esc(b.label) + "</button>";
    }).join("");
  }

  /* ---------- 帮手 ---------- */
  function memberBody(st, d) {
    var b = d.board || {};
    var now = sec(T("st.nowTitle"), '<p class="now-line" id="d-now">' + esc((b.status_line || "").trim() || T("st.nowIdle")) +
      '</p><ul class="acts" id="d-acts"></ul>');
    var sched = st.runner === "scheduled";
    var cfg = '<div class="grid">' +
      '<div class="f"' + (sched ? " hidden" : "") + '><label for="d-acct">' + esc(T("st.acct")) + '</label><select id="d-acct"></select></div>' +
      '<div class="f"' + (sched ? " hidden" : "") + '><label for="d-model">' + esc(T("st.model")) + '</label><select id="d-model"></select></div>' +
      "</div>" +
      '<details class="more"' + (sched ? " open" : "") + "><summary>" + esc(T("st.advanced")) + '</summary><div class="grid" style="margin-top:8px">' +
      '<div class="f"><label for="d-mode">' + esc(T("st.labelMode")) + '</label><select id="d-mode">' +
      '<option value="pi">' + esc(T("st.modePi")) + '</option><option value="sched">' + esc(T("st.modeSched")) + "</option></select></div>" +
      '<div class="f" id="d-every-f"' + (sched ? "" : " hidden") + '><label for="d-every">' + esc(T("st.everyMin")) +
      '</label><input id="d-every" type="number" min="5" value="' + esc((st.runner_args || {}).every_min || 30) + '"></div>' +
      "</div></details>" +
      '<div style="margin-top:10px"><button class="btn pri" id="d-save" type="button">' + esc(T("st.save")) + "</button></div>";
    var today = T("st.todayLine", { n: (d.today || {}).done || 0 });
    var q = d.quota && d.quota.ok ? (d.quota.windows || {}) : null;
    var w = q && (q.h5 || q.week || q.month);
    if (w) { today += " · " + T("st.quotaLine", { n: Math.round(w.pct) }); }
    return now + sec(T("st.config"), cfg) + sec(T("st.today"), '<p style="margin:0;font-size:13px">' + esc(today) + "</p>");
  }
  function wireMember(st) {
    var sched = st.runner === "scheduled";
    $("#d-mode").value = sched ? "sched" : "pi";
    $("#d-mode").onchange = function () {
      var s = this.value === "sched";
      $("#d-every-f").hidden = !s;
      $("#d-acct").parentNode.hidden = s;
      $("#d-model").parentNode.hidden = s;
    };
    NS.fillAcctSelect($("#d-acct"), st.account);
    var model = (st.pi || {}).model_id || (st.pi || {}).model || "";
    NS.fillModel($("#d-model"), NS.acctOf($("#d-acct").value), model);
    $("#d-acct").onchange = function () { NS.fillModel($("#d-model"), NS.acctOf(this.value), ""); };
    $("#d-save").onclick = function () {
      var btn = this;
      var done = function (r) {
        if (!r || !r.ok) { NS.pageMsg((r && ((r.errors || []).join("；") || r.text)) || T("st.saveFailDefault")); return; }
        NS.pageMsg(T("st.saved", { id: NS.shownName(st) }), "ok");
        return NS.load().then(refresh);
      };
      btn.disabled = true;
      var p;
      if ($("#d-mode").value === "sched") {
        p = NS.saveStation(Object.assign({}, st, { client: "", runner: "scheduled", account: "",
          runner_args: { every_min: Math.max(5, Number($("#d-every").value) || 30) } }));
      } else {
        var aid = $("#d-acct").value, m = ($("#d-model").value || "").trim();
        if (!aid || !m) { NS.pageMsg(T("st.needAcctModel")); btn.disabled = false; return; }
        p = NS.helperPayload(st, aid, m).then(NS.saveStation);
      }
      p.then(done).catch(function (e) { NS.pageMsg(String(e)); }).then(function () { btn.disabled = false; });
    };
    var off = st.enabled === false;
    foot([{ act: off ? "dutyOn" : "dutyOff", label: T(off ? "st.dutyOn" : "st.dutyOff") }, { act: "copy", label: T("st.copyOne") },
          "|", { act: "del", label: T("st.del"), danger: true }]);
  }

  /* ---------- 编程助手 ---------- */
  function leaderBody(st, sm) {
    var p = NS.projectOf(st);
    var proj = p ? '<p style="margin:0;font-size:13.5px"><code>' + esc(p.root) + "</code></p>" : '<p class="hint" style="margin:0">' +
      esc(T("st.noProjectLong")) + "</p>";
    proj += '<div class="addrow"><input id="d-folder" type="text" placeholder="' + esc(T("st.leaderFolderPh")) + '">' +
      '<button class="mbtn" id="d-bind" type="button">' + esc(p ? T("st.change") : T("st.bind")) + "</button></div>";
    var out = sec(T("st.projTitle"), proj);
    if (p) {
      var rules = (p.rules || []).map(function (r, i) {
        return "<li><span>" + esc(r) + '</span><button class="x" type="button" data-rule="' + i + '" title="' + esc(T("st.del")) + '">✕</button></li>';
      }).join("");
      out += sec(T("st.rulesTitle"), '<ul class="rules">' + (rules || '<li class="hint">' + esc(T("st.noRules")) + "</li>") + "</ul>" +
        '<div class="addrow"><input id="d-rule" type="text" maxlength="200" placeholder="' + esc(T("st.rulePh")) + '">' +
        '<button class="mbtn" id="d-rule-add" type="button">' + esc(T("st.add")) + "</button></div>");
      out += sec(T("st.testTitle"), '<p class="hint" style="margin:0 0 6px">' + esc(T("st.testHint")) + "</p>" +
        '<div class="addrow" style="margin-top:0"><input id="d-test" type="text" value="' + esc(p.test_cmd || "") + '" placeholder="' +
        esc(T("st.testNone")) + '"><button class="mbtn" id="d-test-save" type="button">' + esc(T("st.save")) + "</button></div>" +
        '<div class="guess" id="d-guess" hidden></div>' +
        '<details class="more"' + (p.prep_cmd ? " open" : "") + "><summary>" + esc(T("st.prepTitle")) + "</summary>" +
        '<div class="addrow"><input id="d-prep" type="text" value="' + esc(p.prep_cmd || "") + '" placeholder="' + esc(T("st.prepPh")) + '">' +
        '<button class="mbtn" id="d-prep-save" type="button">' + esc(T("st.save")) + "</button></div></details>");
    }
    var conn = sm.old_url ? '<span class="pill amber">' + esc(T("st.oldConn")) + "</span> " + esc(T("st.oldConnWhy", { app: sm.client_label || "" }))
      : sm.need_project ? esc(T("st.connNeedProject")) : esc(T("st.connOk2", { app: sm.client_label || T("st.yourApp") }));
    out += sec(T("st.connTitle"), '<p style="margin:0;font-size:13px">' + conn + "</p>" +
      '<div style="margin-top:8px"><button class="mbtn" id="d-summon" type="button">' + esc(T("st.howTo")) + "</button></div>");
    return out;
  }
  function saveProject(p, fields) {
    return api("/api/projects/" + encodeURIComponent(p.id), post(fields)).then(function (r) {
      if (!r || !r.ok) { NS.pageMsg((r && (r.text || r.error)) || T("st.saveFailDefault")); return; }
      return NS.load().then(refresh);
    });
  }
  function wireLeader(st) {
    var p = NS.projectOf(st);
    $("#d-bind").onclick = function () {
      var folder = $("#d-folder").value.trim();
      if (!folder) { $("#d-folder").focus(); return; }
      api("/api/projects/bind", post({ leader: st.id, folder: folder })).then(function (r) {
        NS.pageMsg((r && r.text) || "", r && r.ok ? "ok" : "fail");
        return NS.load().then(refresh);
      });
    };
    $("#d-summon").onclick = function () { NS.summon(st.id); };
    if (p) {
      Array.prototype.forEach.call(document.querySelectorAll("#d-body [data-rule]"), function (x) {
        x.onclick = function () {
          var rules = (p.rules || []).slice();
          rules.splice(Number(x.getAttribute("data-rule")), 1);
          saveProject(p, { rules: rules });
        };
      });
      $("#d-rule-add").onclick = function () {
        var t = $("#d-rule").value.trim();
        if (t) { saveProject(p, { rules: (p.rules || []).concat([t]) }); }
      };
      $("#d-test-save").onclick = function () { saveProject(p, { test_cmd: $("#d-test").value.trim() }); };
      $("#d-prep-save").onclick = function () { saveProject(p, { prep_cmd: $("#d-prep").value.trim() }); };
      if (!p.test_cmd) {
        api("/api/projects/" + encodeURIComponent(p.id) + "/guess").then(function (g) {
          var box = $("#d-guess");
          if (!box || !g || !g.test_cmd) { return; }
          box.hidden = false;
          box.innerHTML = esc(T("st.guess")) + " <code>" + esc(g.test_cmd) + '</code><button class="mbtn" type="button" id="d-guess-use">' +
            esc(T("st.useThis")) + "</button>";
          $("#d-guess-use").onclick = function () { saveProject(p, { test_cmd: g.test_cmd }); };
        });
      }
    }
    foot(["|", { act: "del", label: T("st.del"), danger: true }]);
  }

  /* ---------- 开 / 关 / 刷新 ---------- */
  function refresh() {
    if (!curId || $("#drawer").hidden) { return Promise.resolve(); }
    var st = NS.defOf(curId);
    if (!st) { closeDrawer(); return Promise.resolve(); }
    var lead = st.role === "leader";
    NS.drawAvatar($("#d-cat"), st, NS.memberIndex(st.id));
    $("#d-name").textContent = NS.shownName(st) + " ✎";
    var b = NS.boardOf(st.id);
    $("#d-sub").textContent = lead ? T("st.badgeTopLeader") + " · " + (b.word || "") : (b.word || "");
    var want = lead ? api("/api/summon/" + encodeURIComponent(st.id)) : api("/api/stations/detail?id=" + encodeURIComponent(st.id));
    return want.then(function (d) {
      if (curId !== st.id) { return; }
      $("#d-body").innerHTML = lead ? leaderBody(st, d || {}) : memberBody(st, d || {});
      if (lead) { wireLeader(st); } else { wireMember(st); refreshLive(); }
    }).catch(function (e) { $("#d-body").innerHTML = sec(T("st.noDetail"), esc(String(e))); });
  }
  function openDrawer(id) {
    curId = id;
    $("#drawer").hidden = false;
    $("#drawerBack").hidden = false;
    $("#d-body").innerHTML = '<div class="dsec"><p class="hint">' + esc(T("st.loading")) + "</p></div>";
    $("#d-foot").innerHTML = "";
    stopLive();
    var st = NS.defOf(id);
    if (st && st.role !== "leader") { liveTimer = setInterval(refreshLive, 3000); }
    refresh();
  }
  function closeDrawer() { $("#drawer").hidden = true; $("#drawerBack").hidden = true; stopLive(); curId = null; }
  $("#d-close").onclick = closeDrawer;
  $("#drawerBack").onclick = closeDrawer;
  $("#d-cat").onclick = function () { if (curId) { NS.openLook(curId); } };
  $("#d-name").onclick = function () { if (curId && NS.openRename) { NS.openRename(curId); } };
  $("#d-foot").addEventListener("click", function (ev) {
    var act = ev.target.getAttribute && ev.target.getAttribute("data-foot");
    var st = curId && NS.defOf(curId);
    if (!act || !st) { return; }
    if (act === "dutyOn" || act === "dutyOff") { NS.duty(st.id, act === "dutyOn"); }
    else if (act === "copy") { NS.copyStation(st.id); }
    else if (act === "del") { NS.askDel(st.id); }
  });
  NS.openDrawer = openDrawer;
  NS.closeDrawer = closeDrawer;
  NS.refreshDrawer = refresh;
})();
