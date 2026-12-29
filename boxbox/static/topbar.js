/* 各页共用的顶栏（各页宽度、内容保持一致）。
   用法：页面里放 <header id="bx-top"></header>，再 <script src="/static/topbar.js"></script>。
   - 导航只有 任务 / 帮手 / 账号 / 设置；当前页高亮。左上角「猫猫盒子」回办公室。
   - 平时右边什么都不放：自检有不过的项、或者盒子连不上时才出一个红按钮（点了去自检）。
     自检一次要快一秒，只在打开页面时和之后每 2 分钟问一次。
   - 顶栏不数决策数、没有横幅；提醒统一读 /api/meta 的 alerts，在办公室顶部提示条里看。
   - 页面想拿到同一份数据（省一次轮询）：监听 window 上的 "bx-top" 事件，detail = {alive, meta}。
   语言：顶栏自己的文案在本文件里两张表（zh / en），跟 i18n.js 共用 bx-lang 这一个键；
   页面还没引 i18n.js 时（看板 / 工位 / 自检页）就用本地的判断，行为一样。 */
(function () {
  var TOP_ZH = {
    brand: "猫猫盒子",
    navBoard: "任务",
    navStations: "帮手",
    navAccounts: "账号",
    navSettings: "设置",
    checkBad: "自检：{n} 项要处理",
    down: "猫猫盒子没在跑",
    downTitle: "双击猫猫盒子的 exe 打开它",
    brandTitle: "agentboxbox",
    alive: "猫猫盒子在跑 · 版本 {v}（更新于 {t}）。点开看自检",
  };
  var TOP_EN = {
    brand: "agentboxbox",
    navBoard: "Tasks",
    navStations: "Helpers",
    navAccounts: "Accounts",
    navSettings: "Settings",
    checkBad: "Check: {n} to fix",
    down: "agentboxbox is not running",
    downTitle: "Double-click the agentboxbox exe to open it",
    brandTitle: "agentboxbox",
    alive: "agentboxbox is running · version {v} (updated {t}). Click to see the health check",
  };
  function curLang() {
    if (window.BXi18n) { return window.BXi18n.lang(); }
    try {
      var m = localStorage.getItem("bx-lang");
      if (m === "zh" || m === "en") { return m; }
    } catch (e) { }
    return /^zh/i.test(navigator.language || "") ? "zh" : "en";
  }
  function T() { return curLang() === "en" ? TOP_EN : TOP_ZH; }
  var css = [
    "#bx-top{flex:none;border-top:3px solid #e5484d;display:flex;align-items:center;gap:8px 22px;flex-wrap:wrap;"
    + "padding:9px 16px 8px;border-bottom:1px solid #2a2a37;background:#15151e;"
    + "font-family:'Microsoft YaHei','PingFang SC',system-ui,sans-serif;font-size:13.5px;color:#e5e7eb;position:relative;z-index:20}",
    "#bx-top.down{border-top-color:#ff4d4f}",
    "#bx-top .bx-brand{font-weight:700;font-size:24px;color:#fff;text-decoration:none;line-height:1;letter-spacing:.5px}",
    "#bx-top .bx-nav{display:flex;gap:18px}",
    "#bx-top .bx-nav a{color:#9ca3af;text-decoration:none}",
    "#bx-top .bx-nav a:hover{color:#fff;text-decoration:underline;text-underline-offset:4px}",
    "#bx-top .bx-nav a.cur{color:#fff;font-weight:600}",
    "#bx-top .bx-end{margin-left:auto;display:flex;gap:18px;align-items:center;font-size:12.5px;color:#9ca3af}",
    "#bx-top .bx-core{all:unset;cursor:pointer;display:inline-flex;align-items:center;gap:6px;padding:3px 10px;"
    + "background:#3a1517;border:1px solid #e5484d;color:#ffb4b6}",
    "#bx-top .bx-core:hover{background:#4a1b1e;color:#fff}",
    "#bx-top .bx-dot{width:8px;height:8px;border-radius:50%;background:#ff4d4f}",
    "[hidden]{display:none!important}"
  ].join("\n");
  var st = document.createElement("style"); st.textContent = css; document.head.appendChild(st);

  var path = location.pathname;
  var cur = path === "/board" ? "board"
    : path === "/stations" ? "stations"
    : path === "/accounts" ? "accounts"
    : (path === "/settings" || path === "/doctor") ? "settings" : "";
  var top = document.getElementById("bx-top");
  if (!top) { top = document.createElement("header"); top.id = "bx-top"; document.body.insertBefore(top, document.body.firstChild); }

  /* 品牌名：中文界面「猫猫盒子」，英文界面 agentboxbox */
  function brandHtml(l) {
    var t = l === "en" ? TOP_EN : TOP_ZH;
    return '<a class="bx-brand" href="/" title="' + t.brandTitle + '">' + t.brand + '</a>';
  }
  function renderTop() {
    var l = curLang(), t = T();
    function nav(href, key, name) { return '<a href="' + href + '"' + (cur === key ? ' class="cur"' : "") + ">" + name + "</a>"; }
    top.innerHTML =
      brandHtml(l) +
      '<nav class="bx-nav">' + nav("/board", "board", t.navBoard) + nav("/stations", "stations", t.navStations) +
      nav("/accounts", "accounts", t.navAccounts) + nav("/settings", "settings", t.navSettings) + "</nav>" +
      '<div class="bx-end">' +
      '<button type="button" class="bx-core" id="bx-core" hidden><span class="bx-dot"></span><span id="bx-core-t"></span></button>' +
      "</div>";
    var core = document.getElementById("bx-core");
    core.onclick = function () {
      var ev = new CustomEvent("bx-core-click", { cancelable: true });
      if (window.dispatchEvent(ev)) { location.href = "/doctor"; }   /* 首页会 preventDefault 并打开连接状态面板 */
    };
    paintCore();
  }

  function get(u) { return fetch(u, { cache: "no-store" }).then(function (r) { return r.ok ? r.json() : null; }).catch(function () { return null; }); }

  var alive = true, bad = 0, lastMeta = null;
  /* 红按钮：连不上，或者自检有不过的项；都好就不出现 */
  function paintCore() {
    var core = document.getElementById("bx-core");
    if (!core) { return; }
    var t = T();
    core.hidden = alive && !bad;
    top.classList.toggle("down", !alive);
    document.getElementById("bx-core-t").textContent = !alive ? t.down : t.checkBad.replace("{n}", bad);
    core.title = !alive ? t.downTitle : (lastMeta ? t.alive.replace("{v}", lastMeta.app_version || "?")
      .replace("{t}", new Date().toTimeString().slice(0, 5)) : "");
  }
  function render(meta) {
    alive = !!meta;
    if (meta) { lastMeta = meta; }
    var ver = document.getElementById("bx-app-version");
    if (ver && meta) { ver.textContent = meta.app_version || "?"; }
    paintCore();
  }
  function checkDoctor() {
    if (document.hidden) return;
    get("/api/doctor").then(function (d) {
      if (!d) { return; }
      bad = ((d.summary || {}).fail) || 0;
      paintCore();
    });
  }

  function tick() {
    if (document.hidden) return;   /* 后台标签页不查，回前台后下一拍补上（首页的提醒也听这里） */
    get("/api/meta").then(function (meta) {
      var was = alive;
      render(meta);
      if (meta && !was) { checkDoctor(); }      /* 盒子刚连回来：马上看一眼自检，别等 2 分钟 */
      window.dispatchEvent(new CustomEvent("bx-top", { detail: { alive: !!meta, meta: meta } }));
    });
  }
  window.BXTop = { refresh: tick, recheck: checkDoctor };
  /* 语言换了：顶栏重画一遍 */
  addEventListener("bx-lang-changed", function () { renderTop(); tick(); });
  addEventListener("storage", function (e) { if (e.key === "bx-lang") { renderTop(); tick(); } });
  renderTop();
  tick(); setInterval(tick, 5000);
  checkDoctor(); setInterval(checkDoctor, 120000);
})();
