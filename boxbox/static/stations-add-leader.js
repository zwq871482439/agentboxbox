/* 帮手页「＋ 加一个编程助手」：名字、管哪个项目、用哪个编程软件。
   建好就绑项目（这个项目还没做完的任务交回改送给它），再去「怎么派活」装进那个编程软件。 */
(function () {
  var NS = window.BXST;
  var $ = NS.$, esc = NS.esc, api = NS.api, post = NS.post, T = NS.T;
  var app = "cursor";

  function say(t) { var m = $("#l-msg"); m.hidden = !t; m.textContent = t || ""; }
  function nextName() {
    var base = T("st.newLeaderName"), taken = {};
    NS.getDefs().forEach(function (s) { taken[s.id] = 1; });
    for (var i = 2; i < 50; i++) { if (!taken[base + i]) { return base + i; } }
    return base;
  }
  function open() {
    say("");
    $("#l-id").value = nextName();
    $("#l-folder").value = "";
    $("#l-move").hidden = true;
    /* 派过活的项目列出来点一下就填上；没绑编程助手的排前面 */
    var bound = {};
    NS.getDefs().forEach(function (s) { if (s.role === "leader" && s.project) { bound[s.project] = 1; } });
    var ps = NS.getProjects().slice().sort(function (a, b) { return (bound[a.id] ? 1 : 0) - (bound[b.id] ? 1 : 0); });
    $("#l-chips").innerHTML = ps.map(function (p) {
      return '<button type="button" data-root="' + esc(p.root) + '">' + esc(p.root) + "</button>";
    }).join("");
    $("#leaderDlg").hidden = false;
    $("#l-id").focus();
  }
  $("#l-chips").addEventListener("click", function (ev) {
    var r = ev.target.getAttribute && ev.target.getAttribute("data-root");
    if (r) { $("#l-folder").value = r; }
  });
  $("#l-app").addEventListener("click", function (ev) {
    var a = ev.target.getAttribute && ev.target.getAttribute("data-app");
    if (!a) { return; }
    app = a;
    Array.prototype.forEach.call(document.querySelectorAll("#l-app button"), function (b) { b.classList.toggle("on", b === ev.target); });
  });
  $("#l-cancel").onclick = function () { $("#leaderDlg").hidden = true; };
  $("#l-ok").onclick = function () {
    var name = $("#l-id").value.trim().slice(0, 24), folder = $("#l-folder").value.trim();
    if (!name) { say(T("st.errEmptyId")); return; }
    if (NS.defOf(name)) { say(T("st.idTaken", { id: name })); return; }
    var btn = this;
    btn.disabled = true;
    var lg = (window.BXi18n && window.BXi18n.lang) ? window.BXi18n.lang() : "zh";
    api("/api/stations", post({ id: name, role: "leader", client: app, runner: "manual", enabled: true, lang: lg, add_leader: true }))
      .then(function (r) {
        if (!r || r.ok === false) { say(T("st.addLeaderFail", { why: (r && (r.text || (r.errors || []).join(" "))) || "" })); return; }
        var bound = folder ? api("/api/projects/bind", post({ leader: name, folder: folder, move: true })) : Promise.resolve(null);
        return bound.then(function (b) {
          if (b && b.ok === false) { say(b.text || ""); return NS.load(); }
          $("#leaderDlg").hidden = true;
          if (b && b.text) { NS.pageMsg(b.text, "ok"); }
          return NS.load().then(function () { NS.summon(name); });
        });
      }).catch(function (e) { say(T("st.addLeaderFail", { why: String(e) })); })
      .then(function () { btn.disabled = false; });
  };
  $("#btn-add-leader").onclick = open;
})();
