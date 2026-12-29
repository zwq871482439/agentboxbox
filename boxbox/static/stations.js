/* 帮手页：读数据、画工牌（编程助手 / 上岗 / 没上岗）、换样子、加帮手、上下岗、删除。
   抽屉在 stations-drawer.js，「⋯」菜单和改名在 stations-shared.js，加编程助手在 stations-add-leader.js。词条在 i18n-stations.js。 */
(function () {
  var NS = window.BXST = window.BXST || {};
  function T(k, v) { return window.BXi18n ? window.BXi18n.t(k, v) : k; }
  var U = window.BXu;
  var esc = U.esc, api = U.apiRaw, toNum = U.toNum;
  function $(s) { return document.querySelector(s); }
  function post(obj) { return { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(obj) }; }
  function fmtDT(iso) { return iso ? String(iso).slice(5, 16).replace("T", " ") : ""; }

  var SKIN_CATS = [2, 3, 4, 5, 6];       /* 没配 look 的老帮手：和办公室同一套选猫顺序 */
  var SLOT_ORDER = { A: 0, B: 1, C: 2, D: 3, E: 4, F: 5 };
  var CAT_COUNT = 8;
  var LOOK_SLOTS = {
    head: ["cap", "beanie", "flower", "bow"], face: ["glasses", "sunglasses"],
    neck: ["scarf", "bell", "tie", "bandana"], ears: ["phones"], body: ["hoodie"]
  };

  var defs = [];            // /api/stations_def
  var board = {};           // id -> /api/stations 行（word / status_line / has_key / label）
  var accts = [];           // /api/accounts（不带 key）
  var projs = [];           // /api/projects
  var meta = {};            // /api/meta（编程助手没反应只认这里的 alerts）
  var lastOffline = null;
  var provPromise = null;

  function leaderOffline(sid) {
    return (meta.alerts || []).some(function (a) { return a && a.kind === "leader_quiet" && (!sid || a.station === sid); });
  }
  function projectOf(st) { return projs.filter(function (p) { return p.id === st.project; })[0] || null; }
  function acctOf(id) { return accts.filter(function (a) { return a.id === id; })[0] || null; }
  function defOf(id) { return defs.filter(function (s) { return s.id === id; })[0] || null; }
  function shownName(st) {
    var b = board[st.id] || {};
    return (b.label || st.label || "").trim() || (st.name && st.name !== st.id ? st.name : "") || st.id;
  }
  /* 模型平台清单：加帮手和抽屉里挑模型用，一页只取一次 */
  function providers() {
    if (!provPromise) { provPromise = api("/api/providers").then(function (d) { return (d && d.providers) || []; }).catch(function () { return []; }); }
    return provPromise;
  }
  function modelsOf(list, acct) {
    var p = list.filter(function (x) { return acct && x.id === acct.provider_id; })[0];
    return (p && p.models) || [];
  }

  /* ---------- 头像和样子 ---------- */
  function lookOf(st, mi) {
    var lk = st && st.look && typeof st.look === "object" ? st.look : null;
    if (lk && lk.cat >= 1 && lk.cat <= CAT_COUNT) {
      return { cat: lk.cat, acc: (lk.acc && typeof lk.acc === "object") ? lk.acc : {} };
    }
    return { cat: st && st.role === "leader" ? 1 : SKIN_CATS[(mi || 0) % SKIN_CATS.length], acc: {} };
  }
  function paintCat(cv, spec) {
    if (!cv || !window.renderCatSprite) { return; }
    try {
      var spr = window.renderCatSprite(spec, "sit", 0);
      cv.width = spr.N; cv.height = spr.N;
      var x = cv.getContext("2d");
      x.imageSmoothingEnabled = false;
      x.clearRect(0, 0, cv.width, cv.height);
      x.drawImage(spr.back, 0, 0);
      x.drawImage(spr.front, 0, 0);
    } catch (e) { }
  }
  function drawAvatar(cv, st, mi) {
    var lk = lookOf(st || {}, mi);
    paintCat(cv, { cat: lk.cat, acc: lk.acc, lead: (st || {}).role === "leader" });
  }
  function memberIndex(id) {
    var mi = 0;
    defs.filter(function (s) { return s.role !== "leader"; }).forEach(function (s, i) { if (s.id === id) { mi = i; } });
    return mi;
  }

  var lookDraft = { cat: 2, acc: {} }, lookStation = null;
  function paintLook() {
    $("#lk-cnt").textContent = T("st.pickCount", { n: lookDraft.cat, total: CAT_COUNT });
    paintCat($("#lk-cat"), { cat: lookDraft.cat, acc: lookDraft.acc, lead: !!(lookStation && lookStation.role === "leader") });
  }
  function openLook(id) {
    lookStation = defOf(id);
    if (!lookStation) { return; }
    Object.keys(LOOK_SLOTS).forEach(function (s) {
      var sel = $("#lk-" + s);
      if (sel.options.length <= 1) {
        LOOK_SLOTS[s].forEach(function (a) {
          var o = document.createElement("option");
          o.value = a; o.textContent = T("st.acc." + a);
          sel.appendChild(o);
        });
      }
    });
    var lk = lookOf(lookStation, memberIndex(id));
    lookDraft = { cat: lk.cat, acc: Object.assign({}, lk.acc) };
    Object.keys(LOOK_SLOTS).forEach(function (s) { $("#lk-" + s).value = lookDraft.acc[s] || ""; });
    paintLook();
    $("#lookDlg").hidden = false;
  }
  $("#lk-prev").onclick = function () { lookDraft.cat = ((lookDraft.cat + CAT_COUNT - 2) % CAT_COUNT) + 1; paintLook(); };
  $("#lk-next").onclick = function () { lookDraft.cat = (lookDraft.cat % CAT_COUNT) + 1; paintLook(); };
  Object.keys(LOOK_SLOTS).forEach(function (s) {
    $("#lk-" + s).onchange = function () {
      if (this.value) { lookDraft.acc[s] = this.value; } else { delete lookDraft.acc[s]; }
      paintLook();
    };
  });
  $("#lk-cancel").onclick = function () { $("#lookDlg").hidden = true; lookStation = null; };
  $("#lk-save").onclick = function () {
    var st = lookStation;
    if (!st) { return; }
    var payload = Object.assign({}, st, { look: { cat: lookDraft.cat, acc: Object.assign({}, lookDraft.acc) } });
    api("/api/stations", post(payload)).then(function (r) {
      if (!r || !r.ok) { pageMsg(T("st.lookFail", { why: (r && r.text) || "" }), "fail"); return; }
      $("#lookDlg").hidden = true;
      lookStation = null;
      load().then(function () { if (NS.refreshDrawer) { NS.refreshDrawer(); } });
    }).catch(function (e) { pageMsg(T("st.lookFail", { why: String(e) }), "fail"); });
  };
  /* 招新猫不撞样子：只从没被别的帮手用的底猫号里挑，8 只都用过了才允许重复（和上岗那套同一个规则） */
  function pickFreeCat(used) {
    var taken = used || defs.map(function (s) { return toNum((s.look || {}).cat); });
    var free = [];
    for (var c = 1; c <= CAT_COUNT; c++) { if (taken.indexOf(c) < 0) { free.push(c); } }
    if (!free.length) { return 1 + Math.floor(Math.random() * CAT_COUNT); }
    return free[Math.floor(Math.random() * free.length)];
  }

  /* ---------- 工牌 ---------- */
  function badgeHTML(st) {
    var lead = st.role === "leader";
    var off = !lead && st.enabled === false;
    var b = board[st.id] || {};
    var line = off ? T("st.offWord") : ((b.status_line || "").trim() || b.word || T("st.idle"));
    if (lead && leaderOffline(st.id)) { line = T("st.noReact"); }
    var sub = "";
    if (lead) {
      var p = projectOf(st);
      sub = '<p class="proj">' + (p ? T("st.manages") + " <code>" + esc(p.root) + "</code>" : esc(T("st.noProject"))) + "</p>";
    } else if ((st.pi || {}).model && !off) {
      line = st.pi.model + " · " + line;
    }
    return '<div class="badge ' + (lead ? "leader" : "member") + (off ? " off" : "") + '" data-id="' + esc(st.id) + '">' +
      '<div class="rope"><i class="clip"></i></div>' +
      '<div class="bcard" data-open="' + esc(st.id) + '">' +
        '<div class="btop"><b>' + esc(lead ? T("st.badgeTopLeader") : T("st.badgeTopOff")) + "</b></div>" +
        '<button class="mbtn dots" type="button" data-menu="' + esc(st.id) + '" aria-haspopup="true" title="' + esc(T("st.more")) + '">⋯</button>' +
        '<div class="bbody"><canvas class="avatar" width="32" height="32"></canvas><div class="binfo">' +
          '<p class="bname">' + esc(shownName(st)) + "</p>" + sub +
          '<p class="bline st">' + esc(line) + "</p>" +
        "</div></div></div></div>";
  }
  function bySlot(a, b) {
    var oa = SLOT_ORDER[a.slot] == null ? 9 : SLOT_ORDER[a.slot];
    var ob = SLOT_ORDER[b.slot] == null ? 9 : SLOT_ORDER[b.slot];
    return oa - ob || String(a.id).localeCompare(String(b.id));
  }
  function paintBadges(box, list) {
    box.innerHTML = list.map(badgeHTML).join("");
    Array.prototype.forEach.call(box.querySelectorAll("canvas.avatar"), function (cv, i) {
      if (list[i]) { drawAvatar(cv, list[i], memberIndex(list[i].id)); }
    });
  }
  function render() {
    var leaders = defs.filter(function (s) { return s.role === "leader"; });
    var members = defs.filter(function (s) { return s.role !== "leader" && s.enabled !== false; }).sort(bySlot);
    var offs = defs.filter(function (s) { return s.role !== "leader" && s.enabled === false; }).sort(bySlot);
    lastOffline = leaders.length ? leaderOffline() : null;
    $("#head-count").textContent = T("st.headCount", { m: members.length });
    paintBadges($("#leaders"), leaders);
    if (members.length) { paintBadges($("#badges"), members); }
    else { $("#badges").innerHTML = '<div class="empty">' + esc(T("st.empty")) + "</div>"; }
    $("#off-h").hidden = !offs.length;
    paintBadges($("#offBadges"), offs);
  }

  function load() {
    return Promise.all([
      api("/api/stations_def", { cache: "no-store" }),
      api("/api/stations", { cache: "no-store" }),
      api("/api/meta", { cache: "no-store" }),
      api("/api/accounts", { cache: "no-store" }),
      api("/api/projects", { cache: "no-store" })
    ]).then(function (r) {
      defs = (r[0] && r[0].stations) || [];
      board = {};
      ((r[1] && r[1].stations) || []).forEach(function (row) { board[row.id] = row; });
      meta = r[2] || {};
      accts = (r[3] && r[3].accounts) || [];
      projs = (r[4] && r[4].projects) || [];
      render();
    }).catch(function () {
      $("#badges").innerHTML = '<div class="empty">' + esc(T("st.down")) + "</div>";
    });
  }
  function pageMsg(text, kind) {
    var box = $("#table-msg");
    box.hidden = !text;
    box.textContent = text || "";
    box.className = "msg " + (kind || "fail");
  }
  /* 顶栏 5 秒一次的 /api/meta 顺路拿来判断编程助手掉线，状态变了重画；工牌上的一句话状态也跟着刷 */
  var ticks = 0;
  window.addEventListener("bx-top", function (ev) {
    if (!ev.detail || !ev.detail.meta) { return; }
    meta = ev.detail.meta;
    ticks += 1;
    if (ticks % 3 === 0) { load(); return; }          /* 15 秒重读一次：别的地方派了活、上下岗了，工牌跟上 */
    if (defs.length && leaderOffline() !== lastOffline) { render(); }
  });

  /* ---------- 帮手的配置：账号 + 模型（加帮手和抽屉都用） ---------- */
  /* 把一个 <select> 填成账号清单；没有账号时只有一项「先加一个账号」 */
  function fillAcctSelect(sel, cur) {
    sel.innerHTML = accts.length ? accts.map(function (a) {
      return '<option value="' + esc(a.id) + '">' + esc(T("st.acctOne", { label: a.label, n: (a.users || []).length })) + "</option>";
    }).join("") : '<option value="">' + esc(T("st.noAcct")) + "</option>";
    if (cur && acctOf(cur)) { sel.value = cur; }
  }
  /* 模型下拉跟着账号的平台走；清单里没有这家（自己填地址的）就给一个输入框 */
  function fillModel(box, acct, cur) {
    return providers().then(function (list) {
      var ms = modelsOf(list, acct);
      if (!ms.length) {
        box.outerHTML = '<input id="' + box.id + '" type="text" value="' + esc(cur || "") + '" placeholder="' + esc(T("st.modelPh")) + '">';
        return ms;
      }
      var html = ms.map(function (m) { return '<option value="' + esc(m.id) + '">' + esc(m.name || m.id) + "</option>"; }).join("");
      if (cur && !ms.some(function (m) { return m.id === cur; })) { html = '<option value="' + esc(cur) + '">' + esc(cur) + "</option>" + html; }
      if (box.tagName !== "SELECT") {
        box.outerHTML = '<select id="' + box.id + '">' + html + "</select>";
      } else { box.innerHTML = html; }
      var el = document.getElementById(box.id);
      if (cur) { el.value = cur; }
      return ms;
    });
  }
  /* 一个帮手照账号和模型存：地址、接口、额度都跟账号走，上下文长度按清单里这个模型 */
  function helperPayload(base, aid, modelId) {
    var a = acctOf(aid) || {};
    return providers().then(function (list) {
      var m = modelsOf(list, a).filter(function (x) { return x.id === modelId; })[0] || {};
      var pi = { base_url: a.base_url, api: a.api || "anthropic-messages", model: modelId, model_id: modelId,
                 context_window: m.context || 200000, max_tokens: m.output || 32000 };
      if (a.provider_id) { pi.provider_id = a.provider_id; }
      if (m.reasoning != null) { pi.reasoning = !!m.reasoning; }
      return Object.assign({}, base, { client: "pi", runner: "once", account: aid, pi: pi, quota: a.quota || { mode: "off" } });
    });
  }
  function saveStation(st) {
    return api("/api/stations", post(st));
  }

  /* ---------- 加一个帮手 ---------- */
  function nextName() {
    var base = T("st.newName"), taken = {};
    defs.forEach(function (s) { taken[s.id] = 1; });
    for (var i = 0; i < 26; i++) { var n = base + String.fromCharCode(65 + i); if (!taken[n]) { return n; } }
    return base + (defs.length + 1);
  }
  function openNew() {
    $("#n-msg").hidden = true;
    $("#n-id").value = nextName();
    fillAcctSelect($("#n-acct"), (accts[0] || {}).id);
    $("#n-ok").disabled = !accts.length;
    $("#newDlg").hidden = false;
    if (accts.length) { fillModel($("#n-model"), acctOf($("#n-acct").value), ""); }
  }
  $("#n-acct").onchange = function () { fillModel($("#n-model"), acctOf(this.value), ""); };
  /* 就地加一个账号：存好了重读账号清单、选上它（不离开这一页） */
  $("#n-add-acct").onclick = function (ev) {
    ev.preventDefault();
    window.BXAcctDialog.open({ onSaved: function (acct) {
      load().then(function () { openNew(); if (acct && acct.id) { $("#n-acct").value = acct.id; $("#n-acct").onchange(); } });
    } });
  };
  $("#n-cancel").onclick = function () { $("#newDlg").hidden = true; };
  $("#n-ok").onclick = function () {
    var id = $("#n-id").value.trim(), aid = $("#n-acct").value, model = ($("#n-model").value || "").trim();
    var say = function (t) { $("#n-msg").hidden = false; $("#n-msg").textContent = t; };
    if (!id) { say(T("st.errEmptyId")); return; }
    if (defOf(id)) { say(T("st.idTaken", { id: id })); return; }
    if (!aid || !model) { say(T("st.needAcctModel")); return; }
    var btn = this;
    btn.disabled = true;
    helperPayload({ id: id, role: "member", enabled: true, look: { cat: pickFreeCat(), acc: {} } }, aid, model)
      .then(saveStation).then(function (r) {
        if (!r || !r.ok) { say((r && (r.errors || []).join("；")) || (r && r.text) || T("st.saveFailDefault")); return; }
        $("#newDlg").hidden = true;
        pageMsg(T("st.saved", { id: id }) + (r.text ? " " + r.text : ""), "ok");
        return load();
      }).catch(function (e) { say(String(e)); })
      .then(function () { btn.disabled = false; });
  };
  $("#btn-new").onclick = openNew;
  /* 从首页 /#recruit 跳过来：直接弹加帮手 */
  if (location.hash === "#recruit") { setTimeout(function () { load().then(openNew); }, 0); }

  /* ---------- 复制、删除、上下岗 ---------- */
  function copyStation(id) {
    api("/api/stations/copy", post({ id: id })).then(function (r) {
      if (!r || !r.ok) { pageMsg(T("st.copyFail", { why: (r && r.text) || "" })); return; }
      /* 上岗了就说复制出谁；六个满了存成没上岗，照核心的话说 */
      pageMsg(r.station.slot ? T("st.copyOk", { id: r.station.id }) : (r.text || T("st.copyOk", { id: r.station.id })), "ok");
      load();
    }).catch(function (e) { pageMsg(T("st.copyFail", { why: String(e) })); });
  }
  var dlgYes = null;
  function askDelete(text, yes, title) {
    $("#del-title").textContent = title || T("st.delTitle2");
    $("#del-text").textContent = text;
    $("#delDlg").hidden = false;
    dlgYes = yes;
  }
  function askDel(id) {
    var b = board[id] || {};
    if (b.task_id && b.title) { askDelete(T("st.askDelBusy", { id: id, title: b.title }), function () { doDelete(id, true); }); }
    else { askDelete(T("st.askDel", { id: id }), function () { doDelete(id, false); }); }
  }
  function doDelete(id, confirmIt) {
    api("/api/stations/delete", post({ id: id, confirm: !!confirmIt })).then(function (r) {
      if (r && r.code === "busy") { askDelete(r.text + T("st.askSure"), function () { doDelete(id, true); }); return; }
      if (!r || !r.ok) { pageMsg(T("st.delFail", { why: (r && r.text) || "" })); return; }
      var cut = (r.interrupted || []).length ? T("st.delCut", { n: r.interrupted.length }) : "";
      pageMsg(T("st.delOk", { id: id, cut: cut, extra: r.text ? " " + r.text : "" }), "ok");
      if (NS.closeDrawer) { NS.closeDrawer(); }
      load();
    }).catch(function (e) { pageMsg(T("st.delFail", { why: String(e) })); });
  }
  $("#del-no").onclick = function () { $("#delDlg").hidden = true; dlgYes = null; };
  $("#del-yes").onclick = function () { $("#delDlg").hidden = true; var f = dlgYes; dlgYes = null; if (f) { f(); } };

  /* 上岗 / 下岗：在干活的问「做完再下 / 现在停」；六个都满了照核心的话说 */
  var dutyId = null;
  function duty(id, on, when) {
    var body = { id: id, on: !!on };
    if (when) { body.when = when; }
    api("/api/stations/duty", post(body)).then(function (r) {
      if (r && r.code === "busy") {
        dutyId = id;
        $("#duty-text").textContent = r.text || "";
        $("#dutyDlg").hidden = false;
        return;
      }
      pageMsg((r && r.text) || "", r && r.ok ? "ok" : "fail");
      load().then(function () { if (NS.refreshDrawer) { NS.refreshDrawer(); } });
    }).catch(function (e) { pageMsg(String(e), "fail"); });
  }
  $("#duty-cancel").onclick = function () { $("#dutyDlg").hidden = true; dutyId = null; };
  $("#duty-after").onclick = function () { $("#dutyDlg").hidden = true; duty(dutyId, false, "after"); };
  $("#duty-now").onclick = function () { $("#dutyDlg").hidden = true; duty(dutyId, false, "now"); };

  /* 「怎么派活」：去首页的抽屉（装进编程软件 / 贴一段话） */
  function summon(sid) { location.href = "/#summon=" + encodeURIComponent(sid); }

  /* 抽屉、菜单、加编程助手要用的都挂上来 */
  Object.assign(NS, {
    $: $, esc: esc, api: api, post: post, fmtDT: fmtDT, T: T, load: load, pageMsg: pageMsg, summon: summon,
    drawAvatar: drawAvatar, memberIndex: memberIndex, openLook: openLook, copyStation: copyStation, askDel: askDel,
    duty: duty, shownName: shownName, projectOf: projectOf, acctOf: acctOf, defOf: defOf,
    fillAcctSelect: fillAcctSelect, fillModel: fillModel, helperPayload: helperPayload, saveStation: saveStation,
    getDefs: function () { return defs; }, getProjects: function () { return projs; },
    boardOf: function (id) { return board[id] || {}; },
    labelOf: function (id) { return ((board[id] || {}).label || "").trim(); }
  });
  addEventListener("bx-lang-changed", function () { if (defs.length) { render(); } });
  load();
  window.BXStations = { load: load, pageMsg: pageMsg, summon: summon, pickFreeCat: pickFreeCat };
})();
