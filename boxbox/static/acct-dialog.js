/* 加账号小窗：平台 → key → 名字（高级里是接口地址、接口类型、额度查询）。
   账号页、上岗窗口、帮手页都用它：
     window.BXAcctDialog.open({ onSaved: function (acct) {} })    新建一个账号
     window.BXAcctDialog.open({ account: {...}, onSaved: fn })    换这个账号的 key
   存之前先测连接：连不上不存，说清为什么（key 错了 / 地址连不上 / 额度用完）。
   样式自己带（.acd-*），米白像素风：在深色首页和米白账号页上都读得清。 */
(function () {
  "use strict";
  var CSS_DONE = false;
  var provList = null;      /* 模型平台清单（provider.js 那份），取一次就够 */

  function T(k, vars) { return window.BXi18n ? window.BXi18n.t("ad." + k, vars) : k; }
  var esc = window.BXu.esc;
  function post(path, body) {
    return fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })
      .then(function (r) { return r.json(); });
  }
  function providers() {
    if (provList) { return Promise.resolve(provList); }
    var p = window.BXProviders && window.BXProviders.list
      ? window.BXProviders.list()
      : fetch("/api/providers", { cache: "no-store" }).then(function (r) { return r.json(); })
        .then(function (d) { return (d && d.providers) || []; });
    return p.then(function (list) { provList = list || []; return provList; });
  }

  /* 认得出的平台：额度怎么查按主机名定（跟核心 quota 那套口径一样） */
  var QUOTA_HOSTS = {
    "api.kimi.com": "kimi_code", "open.bigmodel.cn": "glm_coding_plan",
    "minimaxi.com": "minimax_token_plan", "minimax.cn": "minimax_token_plan"
  };
  var API_TYPES = ["anthropic-messages", "openai-completions", "openai-responses", "google-generative-ai"];
  var API_WORDS = {
    "anthropic-messages": "apiAnthropic", "openai-completions": "apiOpenai",
    "openai-responses": "apiResponses", "google-generative-ai": "apiGemini"
  };

  function hostOf(url) {
    var s = String(url || "").trim().toLowerCase();
    s = s.replace(/^[a-z][a-z0-9+.-]*:\/\//, "");
    s = s.split("/")[0].split("?")[0].split("#")[0];
    if (s.indexOf("@") >= 0) { s = s.split("@").pop(); }
    return s.replace(/:\d+$/, "");
  }
  function adapterOf(url) {
    var host = hostOf(url);
    if (!host) { return ""; }
    var keys = Object.keys(QUOTA_HOSTS);
    for (var i = 0; i < keys.length; i++) {
      if (host === keys[i] || host.slice(-(keys[i].length + 1)) === "." + keys[i]) { return QUOTA_HOSTS[keys[i]]; }
    }
    return "";
  }

  function injectCss() {
    if (CSS_DONE) { return; }
    CSS_DONE = true;
    var s = document.createElement("style");
    s.textContent = [
      ".acd-mask{position:fixed;inset:0;z-index:120;background:rgba(10,8,6,.45);display:flex;align-items:center;justify-content:center;padding:20px}",
      ".acd-box{width:min(560px,100%);max-height:calc(100vh - 48px);overflow:auto;background:#fbf3e1;color:#2b1d12;",
      "border:3px solid #2b1d12;box-shadow:6px 6px 0 rgba(0,0,0,.4);font:14px/1.6 \"Microsoft YaHei\",\"PingFang SC\",system-ui,sans-serif}",
      ".acd-title{padding:8px 14px;background:#6b4a2f;color:#fff8e7;font-size:15px;font-weight:700;border-bottom:3px solid #2b1d12}",
      ".acd-body{padding:12px 16px}",
      ".acd-foot{display:flex;gap:10px;justify-content:flex-end;padding:12px 16px;border-top:3px solid #2b1d12;background:#f3e7c9}",
      ".acd-box label{display:block;margin:0 0 5px;color:#3b2a1a;font-size:13px}",
      ".acd-box input,.acd-box select{width:100%;padding:6px 9px;background:#fff;color:#2b1d12;border:2px solid #2b1d12;border-radius:0;font:inherit}",
      ".acd-box input:focus,.acd-box select:focus{outline:3px solid #3f9b4f;outline-offset:1px}",
      ".acd-box .acd-row{margin-top:10px}",
      ".acd-box .acd-adv{margin-top:12px;border:2px solid #2b1d12;background:#f6ecd6;padding:8px 12px}",
      ".acd-box .acd-adv>summary{cursor:pointer;font-weight:700;font-size:13px;color:#3b2a1a}",
      ".acd-box .acd-msg{margin-top:10px;padding:8px 12px;border:2px solid #2b1d12;background:#fdf8ec;font-size:13px}",
      ".acd-box .acd-msg.ok{background:#e2f3e2;color:#215c2c}",
      ".acd-box .acd-msg.fail{background:#fbe3df;color:#8c2318}",
      ".acd-box .acd-msg.wait{background:#fdf3d8;color:#6b4a2f}",
      ".acd-box .acd-hint{color:#4a3728;font-size:12.5px;margin:4px 0 0}",
      ".acd-box button{padding:6px 16px;background:#6b4a2f;color:#fff8e7;border:2px solid #2b1d12;border-radius:0;",
      "box-shadow:3px 3px 0 rgba(0,0,0,.35);font:inherit;cursor:pointer}",
      ".acd-box button:hover{background:#7d5836}",
      ".acd-box button.main{background:#3f9b4f;color:#fff}",
      ".acd-box button.main:hover{background:#48ac59}",
      ".acd-box button[disabled]{opacity:.5;cursor:default}",
      ".acd-box button.small{padding:4px 10px;font-size:12.5px}",
      ".acd-box .acd-grid{display:grid;grid-template-columns:1fr 1fr;gap:10px 12px}",
      "@media (max-width:560px){.acd-box .acd-grid{grid-template-columns:1fr}}"
    ].join("");
    document.head.appendChild(s);
  }

  /* state → 人话（跟 /api/pi/check 那一套状态对应） */
  function whyOf(state) {
    if (state === "auth") { return T("whyAuth"); }
    if (state === "unreachable") { return T("whyUnreachable"); }
    if (state === "quota") { return T("whyQuota"); }
    if (state === "busy") { return T("whyBusy"); }
    if (state === "limited") { return T("whyLimited"); }
    if (state === "route") { return T("whyRoute"); }
    return T("whyUnknown");
  }

  function open(opts) {
    opts = opts || {};
    var edit = opts.account || null;         /* 给了就是换这个账号的 key */
    var onSaved = opts.onSaved || function () { };
    injectCss();

    var mask = document.createElement("div");
    mask.className = "acd-mask";
    mask.innerHTML =
      '<div class="acd-box" role="dialog">' +
      '<div class="acd-title">' + esc(edit ? T("changeTitle", { label: edit.label || edit.id }) : T("title")) + "</div>" +
      '<div class="acd-body">' +
      '<div class="acd-row"><label for="acd-prov">' + esc(T("platform")) + "</label>" +
      '<select id="acd-prov"></select></div>' +
      '<div class="acd-row"><label for="acd-key">' + esc(T("key")) + "</label>" +
      '<input id="acd-key" type="password" autocomplete="off" placeholder="' + esc(T("keyPh")) + '">' +
      '<p class="acd-hint">' + esc(T("keyHint")) + "</p></div>" +
      '<div class="acd-row"><label for="acd-name">' + esc(T("name")) + "</label>" +
      '<input id="acd-name" type="text" maxlength="40" placeholder="' + esc(T("namePh")) + '"></div>' +
      '<details class="acd-adv"><summary>' + esc(T("adv")) + "</summary>" +
      '<div class="acd-grid acd-row"><div><label for="acd-base">' + esc(T("base")) + "</label>" +
      '<input id="acd-base" type="text"></div>' +
      '<div><label for="acd-api">' + esc(T("api")) + '</label><select id="acd-api"></select></div></div>' +
      '<div class="acd-row" id="acd-model-row" hidden><label for="acd-model">' + esc(T("model")) + "</label>" +
      '<input id="acd-model" type="text" placeholder="' + esc(T("modelPh")) + '"></div>' +
      '<div class="acd-row"><label for="acd-quota">' + esc(T("quota")) + "</label>" +
      '<select id="acd-quota"></select></div>' +
      "</details>" +
      '<div class="acd-msg" id="acd-msg" hidden></div>' +
      "</div>" +
      '<div class="acd-foot"><button type="button" id="acd-cancel">' + esc(T("cancel")) + "</button>" +
      '<button type="button" id="acd-test">' + esc(T("test")) + "</button>" +
      '<button type="button" class="main" id="acd-save">' + esc(T("save")) + "</button></div>" +
      "</div>";
    document.body.appendChild(mask);

    var $ = function (s) { return mask.querySelector(s); };
    var msgBox = $("#acd-msg");
    function msg(text, kind) {
      msgBox.hidden = !text;
      msgBox.textContent = text || "";
      msgBox.className = "acd-msg" + (kind ? " " + kind : "");
    }
    function close() { mask.remove(); }

    var apiSel = $("#acd-api");
    API_TYPES.forEach(function (v) {
      var o = document.createElement("option");
      o.value = v;
      o.textContent = T(API_WORDS[v] || "apiOpenai");
      apiSel.appendChild(o);
    });

    var provSel = $("#acd-prov");
    var other = document.createElement("option");
    other.value = "";
    other.textContent = T("platformOther");
    var platName = "";      /* 当前平台的显示名：名字留空时用它 */

    /* 额度查询：认得出的平台按它的套餐查，认不出的只能不查 */
    function fillQuota() {
      var sel = $("#acd-quota");
      var adapter = adapterOf($("#acd-base").value);
      sel.innerHTML = "";
      if (adapter) {
        var on = document.createElement("option");
        on.value = "after_run";
        on.textContent = T("quotaAfter");
        sel.appendChild(on);
      }
      var off = document.createElement("option");
      off.value = "off";
      off.textContent = T("quotaOff");
      sel.appendChild(off);
      sel.value = adapter ? "after_run" : "off";
    }

    function applyProvider() {
      var pid = provSel.value;
      platName = "";
      var p = provList.filter(function (x) { return x.id === pid; })[0];
      /* 「其他」：地址自己填，清单里也没有它的模型，测连接要自己写一个模型名 */
      $("#acd-model-row").hidden = !!p;
      if (!p) { mask.querySelector(".acd-adv").open = true; return; }
      platName = p.name || p.id;
      if (p.api) { $("#acd-base").value = p.api; }
      if (p.api_type) { apiSel.value = p.api_type; }
      if (!$("#acd-name").value) { $("#acd-name").placeholder = platName; }
      fillQuota();
    }
    provSel.onchange = applyProvider;
    $("#acd-base").onchange = fillQuota;
    /* 换 key 时没碰过额度查询，就不把它发回去：后台照旧（不会被这里按地址猜的默认值盖掉，用这个账号的帮手也不跟着变） */
    var quotaTouched = false;
    $("#acd-quota").onchange = function () { quotaTouched = true; };

    providers().then(function (list) {
      list.slice().sort(function (a, b) { return String(a.name || a.id).localeCompare(String(b.name || b.id)); })
        .forEach(function (p) {
          var o = document.createElement("option");
          o.value = p.id;
          o.textContent = p.name || p.id;
          provSel.appendChild(o);
        });
      provSel.appendChild(other);
      if (edit) {
        /* 换 key：平台、地址、名字、额度查询都照账号原来的来，只换 key */
        var known = list.some(function (p) { return p.id === (edit.provider_id || ""); });
        provSel.value = known ? edit.provider_id : "";
        platName = edit.label || "";
        $("#acd-base").value = edit.base_url || "";
        if (edit.api) { apiSel.value = edit.api; }
        $("#acd-name").value = edit.label || "";
        /* 平台不在清单里（自己填的地址、清单改过名）：露出模型名那一行，不然测连接缺模型、又没地方填 */
        $("#acd-model-row").hidden = known;
        if (!known) { mask.querySelector(".acd-adv").open = true; }
        fillQuota();
      } else {
        provSel.value = list.length ? list[0].id : "";
        applyProvider();
      }
    });

    $("#acd-cancel").onclick = close;

    /* 表单里现在的值 */
    function readForm() {
      return {
        label: ($("#acd-name").value || "").trim(),
        base_url: ($("#acd-base").value || "").trim(),
        api: apiSel.value,
        provider_id: provSel.value || "",
        api_key: ($("#acd-key").value || "").trim(),
        model: ($("#acd-model").value || "").trim(),
        quota: { mode: $("#acd-quota").value, adapter: adapterOf($("#acd-base").value) }
      };
    }

    function check() {
      var f = readForm();
      if (!f.base_url || !f.api_key) { msg(T("need"), "fail"); return Promise.resolve(null); }
      msg(T("testing"), "wait");
      return post("/api/accounts/check", {
        base_url: f.base_url, api: f.api, provider_id: f.provider_id, api_key: f.api_key, model: f.model
      }).then(function (r) {
        if (r && r.ok) { msg(T("testOk"), "ok"); return r; }
        msg(whyOf(r && r.state), "fail");
        return null;
      }).catch(function (e) {
        msg(String(e), "fail");
        return null;
      });
    }

    $("#acd-test").onclick = function () {
      var btn = this;
      btn.disabled = true;
      check().then(function () { btn.disabled = false; });
    };

    $("#acd-save").onclick = function () {
      var btn = this;
      var f = readForm();
      if (!f.base_url) { msg(T("need"), "fail"); return; }
      if (!f.api_key) { msg(T("needKey"), "fail"); return; }
      btn.disabled = true;
      msg(T("saving"), "wait");
      /* 存之前先测：连不上不存 */
      check().then(function (r) {
        if (!r) { btn.disabled = false; return; }
        var body = { label: f.label || platName, base_url: f.base_url, api: f.api, provider_id: f.provider_id,
                     quota: f.quota, api_key: f.api_key };
        if (edit) {
          body.id = edit.id;
          if (!quotaTouched) { delete body.quota; }
        }
        return post("/api/accounts", body).then(function (r2) {
          if (!r2 || !r2.ok) {
            msg((r2 && r2.text) || T("saveFail"), "fail");
            btn.disabled = false;
            return;
          }
          msg(T("saved"), "ok");
          close();
          onSaved(r2.account || r2);
        });
      }).catch(function (e) { msg(String(e), "fail"); btn.disabled = false; });
    };
  }

  window.BXAcctDialog = { open: open };
})();
