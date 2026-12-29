/* 账号页 (/accounts)：账号一块一块排开 —— 名字、key（只露后四位）、额度、谁在用、换 key、测试连接、删。
   额度跟帮手页那段「账号」一样：取用这个账号的帮手查到的那份（额度按 key 算，谁用都一样）。 */
(function () {
  "use strict";
  var U = window.BXu;
  var esc = U.esc;

  function T(k, vars) { return window.BXi18n ? window.BXi18n.t(k, vars) : k; }
  function api(path, opt) {
    return fetch(path, opt).then(function (r) { return r.json(); });
  }
  function post(path, body) {
    return api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  }
  function $(s) { return document.querySelector(s); }

  var accts = [];        /* /api/accounts 的账号清单 */
  var defs = {};         /* 工位 id -> /api/stations_def 那一行（名字、模型） */
  var board = {};        /* 工位 id -> /api/stations 那一行（额度摘要） */

  function msg(text, kind) {
    var box = $("#ac-msg");
    box.hidden = !text;
    box.textContent = text || "";
    box.className = "msg " + (kind || "fail");
  }

  /* 名字：显示名优先，没有就用工位号 */
  function nameOf(id) {
    var d = defs[id] || {};
    var r = board[id] || {};
    return (d.label || r.label || "").trim() || id;
  }
  function modelOf(id) {
    var d = defs[id] || {};
    return (d.pi || {}).model || (board[id] || {}).model || "";
  }
  /* 额度：取用这个账号的帮手查到的那份（第一个有数的） */
  function quotaOf(a) {
    var users = a.users || [];
    for (var i = 0; i < users.length; i++) {
      var q = ((board[users[i]] || {}).quota || "").trim();
      if (q) { return q; }
    }
    return "";
  }
  function usersText(a) {
    var users = a.users || [];
    if (!users.length) { return T("ac.nobody"); }
    return users.map(function (id) {
      var m = modelOf(id);
      return nameOf(id) + (m ? "（" + m + "）" : "");
    }).join("、");
  }

  function rowHTML(a) {
    var n = (a.users || []).length;
    var q = quotaOf(a);
    var hasKey = a.has_key && a.key_tail;
    return '<div class="panel acct-panel" data-id="' + esc(a.id) + '">' +
      '<div class="hd">' + esc(a.label || a.id) + "</div>" +
      '<div class="acct-row"><span class="lb">' + esc(T("ac.key")) + "</span>" +
      '<span class="d">' + (hasKey ? esc(T("ac.keyTail", { tail: a.key_tail })) : esc(T("ac.noKey"))) + "</span>" +
      '<span class="sp"></span>' +
      '<button class="mbtn" type="button" data-act="key">' + esc(T("ac.changeKey")) + "</button></div>" +
      '<div class="acct-row"><span class="lb">' + esc(T("ac.quota")) + "</span>" +
      '<span class="d' + (q ? "" : " dim") + '">' + esc(q || T("ac.noQuota")) + "</span></div>" +
      '<div class="acct-row"><span class="lb">' + esc(T("ac.users")) + "</span>" +
      '<span class="d acct-users' + (n ? "" : " dim") + '">' + esc(usersText(a)) + "</span></div>" +
      '<div class="acct-row"><span class="sp"></span>' +
      '<button class="mbtn" type="button" data-act="test">' + esc(T("ac.test")) + "</button>" +
      '<button class="mbtn danger" type="button" data-act="del"' + (n ? " disabled" : "") +
      ' title="' + esc(n ? T("ac.inUse") : T("ac.del")) + '">' + esc(T("ac.del")) + "</button></div>" +
      '<div class="acct-row"><span class="d dim" id="ac-msg-' + esc(a.id) + '"></span></div>' +
      "</div>";
  }

  function render() {
    var helpers = 0;
    accts.forEach(function (a) { helpers += (a.users || []).length; });
    $("#ac-count").textContent = T("ac.count", { n: accts.length, m: helpers });
    $("#ac-empty").hidden = accts.length > 0;
    $("#ac-list").innerHTML = accts.map(rowHTML).join("");
  }

  function load() {
    return Promise.all([
      api("/api/accounts", { cache: "no-store" }),
      api("/api/stations_def", { cache: "no-store" }),
      api("/api/stations", { cache: "no-store" })
    ]).then(function (r) {
      accts = (r[0] && r[0].accounts) || [];
      defs = {};
      ((r[1] && r[1].stations) || []).forEach(function (s) { defs[s.id] = s; });
      board = {};
      ((r[2] && r[2].stations) || []).forEach(function (row) { board[row.id] = row; });
      render();
    }).catch(function () {
      msg(T("ac.loadFail"), "fail");
    });
  }

  /* 每块下面那行小字：测连接 / 换 key 的结果 */
  function say(id, text) {
    var box = document.getElementById("ac-msg-" + id);
    if (!box) { return; }
    box.textContent = text || "";
    box.className = "d dim";
  }

  $("#ac-add").onclick = function () {
    window.BXAcctDialog.open({ onSaved: function () { load(); } });
  };

  $("#ac-list").addEventListener("click", function (ev) {
    var btn = ev.target.closest ? ev.target.closest("button[data-act]") : null;
    if (!btn) { return; }
    var panel = btn.closest(".acct-panel");
    var id = panel && panel.getAttribute("data-id");
    var a = accts.filter(function (x) { return x.id === id; })[0];
    if (!a) { return; }
    var act = btn.getAttribute("data-act");
    if (act === "test") { testAccount(a, btn); return; }
    if (act === "key") { openKey(a); return; }
    if (act === "del") { delAccount(a); }
  });

  function testAccount(a, btn) {
    btn.disabled = true;
    say(a.id, T("ac.testing"));
    post("/api/accounts/check", { id: a.id }).then(function (r) {
      say(a.id, (r && r.ok) ? T("ac.testOk") : T("ac.testFail", { why: (r && r.text) || "" }));
    }).catch(function (e) {
      say(a.id, T("ac.testFail", { why: String(e) }));
    }).then(function () { btn.disabled = false; });
  }

  /* 换 key：同一个小窗，平台和地址照旧，只换 key；存之前先测 */
  function openKey(a) {
    window.BXAcctDialog.open({ account: a, onSaved: function () {
      msg(T("ac.keyOk", { label: a.label || a.id }), "ok");
      load();
    } });
  }

  function delAccount(a) {
    if (!window.confirm(T("ac.delAsk", { label: a.label || a.id }))) { return; }
    post("/api/accounts/delete", { id: a.id }).then(function (r) {
      if (!r || !r.ok) { msg((r && r.text) || T("ac.delFail"), "fail"); return; }
      msg(T("ac.delOk", { label: a.label || a.id }), "ok");
      load();
    }).catch(function (e) { msg(String(e), "fail"); });
  }

  load().then(function () { if (location.hash === "#add") { $("#ac-add").click(); } });   /* 别的页面「＋ 加一个账号」跳过来 */
  addEventListener("bx-lang-changed", function () { render(); });
})();
