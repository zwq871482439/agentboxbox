/* 帮手页的共用小功能：工牌「⋯」菜单、改名小窗，还有编程助手工牌上那句「两个对话在用同一个编程助手」。
   工牌是 stations.js 画的，画完再补，免得那个文件再长就超行数。 */
(function () {
  var NS = window.BXST;
  var $ = NS.$, esc = NS.esc, api = NS.api, post = NS.post, T = NS.T;
  var meta = { alerts: [] };

  /* ---------- 「⋯」菜单：帮手 下岗 / 复制一个 / 删除；编程助手 怎么派活 / 删除。别的都在点工牌打开的抽屉里 ---------- */
  var badgeMenu = document.createElement("div");
  badgeMenu.className = "menu-pop";
  badgeMenu.id = "badge-menu";
  badgeMenu.hidden = true;
  document.body.appendChild(badgeMenu);

  function closeMenus() {
    badgeMenu.hidden = true;
    Array.prototype.forEach.call(document.querySelectorAll("[data-menu]"), function (b) { b.setAttribute("aria-expanded", "false"); });
  }
  function placePop(pop, btn) {
    pop.hidden = false;
    var r = btn.getBoundingClientRect();
    var w = pop.offsetWidth, h = pop.offsetHeight;
    pop.style.left = Math.max(6, Math.min(window.innerWidth - w - 6, r.right - w)) + "px";
    /* 下面放不下就往上开：靠下的工牌，菜单别开到窗口外面 */
    var below = r.bottom + 6;
    pop.style.top = (below + h > window.innerHeight - 6 ? Math.max(6, r.top - h - 6) : below) + "px";
  }
  function menuItems(id) {
    var st = NS.defOf(id) || {};
    if (st.role === "leader") {
      return [{ act: "summon", label: T("st.howTo") }, { act: "del", label: T("st.del") }];
    }
    var off = st.enabled === false;
    return [{ act: off ? "dutyOn" : "dutyOff", label: T(off ? "st.dutyOn" : "st.dutyOff") },
            { act: "copy", label: T("st.copyOne") }, { act: "del", label: T("st.del") }];
  }
  function openBadgeMenu(id, btn) {
    badgeMenu.innerHTML = menuItems(id).map(function (it) {
      return '<button class="mbtn' + (it.act === "del" ? " danger" : "") + '" type="button" data-act="' + it.act + '">' + esc(it.label) + "</button>";
    }).join("");
    badgeMenu.setAttribute("data-id", id);
    placePop(badgeMenu, btn);
    btn.setAttribute("aria-expanded", "true");
  }
  badgeMenu.addEventListener("click", function (ev) {
    var t = ev.target.closest ? ev.target.closest("[data-act]") : null;
    if (!t) { return; }
    var id = badgeMenu.getAttribute("data-id");
    var act = t.getAttribute("data-act");
    closeMenus();
    if (act === "copy") { NS.copyStation(id); }
    else if (act === "summon") { NS.summon(id); }
    else if (act === "dutyOn" || act === "dutyOff") { NS.duty(id, act === "dutyOn"); }
    else if (act === "del") { NS.askDel(id); }
  });

  /* 工牌：点「⋯」开菜单，点工牌本体开抽屉（编程助手、上岗的、没上岗的都一样） */
  ["#leaders", "#badges", "#offBadges"].forEach(function (sel) {
    var box = document.querySelector(sel);
    if (!box) { return; }
    box.addEventListener("click", function (ev) {
      var t = ev.target;
      var mid = t.getAttribute && t.getAttribute("data-menu");
      if (mid) {
        ev.stopPropagation();
        if (!badgeMenu.hidden && badgeMenu.getAttribute("data-id") === mid) { closeMenus(); }
        else { closeMenus(); openBadgeMenu(mid, t); }
        return;
      }
      if (t.closest && t.closest("button")) { return; }
      var card = t.closest && t.closest("[data-open]");
      if (card) { NS.openDrawer(card.getAttribute("data-open")); }
    });
  });
  document.addEventListener("click", function (ev) {
    if (ev.target.closest && (ev.target.closest(".menu-pop") || ev.target.closest("[data-menu]"))) { return; }
    closeMenus();
  });
  document.addEventListener("keydown", function (ev) { if (ev.key === "Escape") { closeMenus(); } });

  /* ---------- 改名：小窗里一个输入框（抽屉里点名字打开） ---------- */
  var renameId = null;
  function openRename(id) {
    renameId = id;
    $("#rename-msg").hidden = true;
    $("#rename-input").value = NS.labelOf(id);
    $("#rename-input").placeholder = id;
    $("#renameDlg").hidden = false;
    $("#rename-input").focus();
  }
  $("#rename-cancel").onclick = function () { $("#renameDlg").hidden = true; };
  $("#rename-ok").onclick = function () {
    var id = renameId;
    if (!id) { return; }
    var label = $("#rename-input").value.trim();
    var btn = this;
    var fail = function (why) { var box = $("#rename-msg"); box.hidden = false; box.textContent = why; };
    btn.disabled = true;
    api("/api/stations/label", post({ id: id, label: label })).then(function (r) {
      if (!r || !r.ok) { fail((r && r.text) || T("st.renameFail", { why: "" })); return; }
      $("#renameDlg").hidden = true;
      NS.pageMsg(T("st.renameOk", { id: id, label: label || id }), "ok");
      return NS.load().then(function () { if (NS.refreshDrawer) { NS.refreshDrawer(); } });
    }).catch(function (e) { fail(T("st.renameFail", { why: String(e) })); })
      .then(function () { btn.disabled = false; });
  };

  /* ---------- 编程助手工牌上补一句「两个对话在用同一个编程助手」「在给几个项目派活」 ---------- */
  function noteFor(id) {
    return (meta.alerts || []).filter(function (a) {
      return a && (a.kind === "leader_shared" || a.kind === "leader_two_projects") && a.station === id;
    })[0] || null;
  }
  function paint() {
    Array.prototype.forEach.call(document.querySelectorAll("#leaders .badge.leader"), function (badge) {
      var old = badge.querySelector(".shared-note");
      if (old) { old.remove(); }
      var hit = noteFor(badge.getAttribute("data-id"));
      if (!hit) { return; }
      var note = document.createElement("p");
      note.className = "note shared-note";
      note.textContent = hit.text || "";
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "mbtn";
      btn.textContent = T("st.addLeader");
      btn.addEventListener("click", function (ev) { ev.stopPropagation(); $("#btn-add-leader").click(); });
      note.appendChild(document.createTextNode(" "));
      note.appendChild(btn);
      var card = badge.querySelector(".bcard"), body = badge.querySelector(".bbody");
      if (card) { card.insertBefore(note, body); }
    });
  }
  var root = document.querySelector("#leaders");
  if (root && window.MutationObserver) { new MutationObserver(paint).observe(root, { childList: true }); }
  addEventListener("bx-top", function (ev) { if (ev.detail && ev.detail.meta) { meta = ev.detail.meta; paint(); } });
  NS.openRename = openRename;
})();
