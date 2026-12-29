/* 上岗流程 · 打工猫那几步：招募（起名选样子）、接入方式（API key 自动跑 / 会话模式）、测试、保存。
   用 key 的接法只挑账号（模型平台 + key，账号页管）和模型；加账号用 acct-dialog.js。依赖 onboard-common.js（先加载）。 */
(function () {
  "use strict";
  var NS = window.BXOB;
  var S = NS.S;
  var $ = NS.$, esc = NS.esc, num = NS.num, api = NS.api, post = NS.post;
  var win = NS.win, catCard = NS.catCard, wireCat = NS.wireCat;
  var dget = NS.dget, draft = NS.draft;

  /* ================= 这一份文件的文案（中文 / 英文） ================= */
  NS.addTxt("member", {
    'access.acctLabel': ['账号', 'Account'],
    'access.acctNew': ['＋ 加一个账号', '+ Add an account'],
    'access.acctNone': ['还没有账号，先加一个', 'No account yet, add one first'],
    'access.connFail': ['没连上：{why}', 'Did not connect: {why}'],
    'access.connected': ['连上了：{model}', 'Connected: {model}'],
    'access.modelLabel': ['模型', 'Model'],
    'access.needAcct': ['先选一个账号', 'Pick an account first'],
    'access.needModel': ['先选模型', 'Pick a model first'],
    'access.testing': ['测试中…', 'Testing…'],
    'access.unreachable': [
      '现在连不上 {host}。先加进来，派给它的任务会等接口通了再开工。',
      'Cannot reach {host} right now. It is added anyway; its tasks wait until the address works.'
    ],
    'access.whyAuth': ['key 不对，去账号页换一把', 'The key is not right; change it on the Accounts page'],
    'access.whyBusy': ['服务商在忙，过一会儿再试', 'The provider is busy; try again later'],
    'access.whyQuota': ['这个账号的额度用完了', 'This account is out of quota'],
    'access.whyRoute': ['地址或接口类型不对，去账号页改', 'The address or type is wrong; fix it on the Accounts page'],
    'access.whyUnknown': ['原因不明，再试一次', 'Unknown reason; try again'],
    'access.copyPath': ['复制路径', 'Copy the path'],
    'access.copyPrompt': ['复制这段话', 'Copy the text'],
    'access.doneBtn': ['接好了', 'Connected'],
    'access.modePi': ['用 API key 自动跑', 'Run it with an API key'],
    'access.modePiDesc': [
      '盒子自己拉起这个帮手，派活就开工。选一个账号（模型平台 + key）和模型。',
      'The box starts the helper by itself and work begins as soon as there is some. Pick an account (platform + key) and a model.'
    ],
    'access.modeSched': ['会话模式', 'Check-in mode'],
    'access.modeSchedDesc': [
      '你的 AI 软件每隔几分钟开一个新对话来领卡，不分是哪个软件，也不用 API key。',
      'Your AI app opens a new chat every few minutes to pick up cards — whichever app it is, ' +
        'and no API key needed.'
    ],
    'access.notFound': ['查不到这个工位', 'station not found'],
    'access.ready': ['已就绪', 'Ready'],
    'access.readyMsg': [
      '先测一下：用 API key 的点「测试连接」，会话模式点「测试」，测通了才算接好',
      'Test first: click “Test connection” for the API key mode, ' +
        'or “Test” for check-in mode. Only then it counts as connected'
    ],
    'access.saveFail': ['保存失败：{why}', 'Could not save: {why}'],
    'access.schedEvery': ['每隔几分钟来领一次活', 'Pick up cards every few minutes'],
    'access.schedHint': [
      '建好定时任务后，等它第一次跑完，再点一次「测试」就能看到「来过了」。',
      'After you set up the timer, wait for its first run, ' +
        'then click “Test” again to see that it has been here.'
    ],
    'access.schedNoPath': ['先点下面的「测试」登记工位，这里就有路径了', 'Click “Test” below to register the station, then the path shows up'],
    'access.schedNoPrompt': ['先点下面的「测试」登记工位，再回来复制', 'Click “Test” below to register the station, then come back to copy it'],
    'access.schedOk': ['来读过了：{state}', 'It has been here: {state}'],
    'access.schedPath': ['任务单文件路径', 'Job list file path'],
    'access.schedPrompt': ['贴进定时任务的那段话', 'Text for the scheduled task'],
    'access.schedTesting': ['正在登记工位并检查…', 'Registering the station and checking…'],
    'access.schedTitle': ['会话模式', 'Check-in mode'],
    'access.schedWait': [
      '还没来过：{state}。照说明在客户端里建好定时任务，等它第一次跑完，这只猫才算接上；再点一次「测试」就能看到「来过了」。',
      'Not here yet: {state}. ' +
        'Set up the timer in your app as described and wait for its first run; ' +
        'then this worker is connected. Click “Test” again to see that it has been here.'
    ],
    'access.seeGuide': ['查看说明', 'Show the guide'],
    'access.test': ['测试', 'Test'],
    'access.title': ['加一个帮手：怎么干活', 'Add a helper: how it works'],
    'access.unknownWhy': ['未知原因', 'unknown reason'],
    'access.whyMember': [
      '编程助手只派活、不自己干：所以至少要加一个帮手。手上没有 API key 也行，另一种接法不用 key。',
      'Your coding assistant only hands work out, so add at least one helper. ' +
        'No API key? The other option needs none.'
    ],
    'recruit.acc': ['换一套配饰', 'Shuffle the extras'],
    'recruit.defaultWorker': ['打工猫猫', 'Worker'],
    'recruit.nameEmpty': ['给帮手起个名字吧', 'Give the helper a name'],
    'recruit.nameHint': ['默认「{name}」，可改。已经有的名字会提醒你换一个。', 'Default “{name}”, you can change it. Names already in use are flagged.'],
    'recruit.nameLabel': ['帮手的名字', 'Helper name'],
    'recruit.nameTaken': ['已经有叫「{name}」的猫了，换一个名字吧', 'A cat called “{name}” already exists, pick another name'],
    'recruit.title': ['加一个帮手', 'Add a helper'],
  });

  /* 把唯一条件写死——首领只派活不干活，没有打工猫就派不了卡。能先跳过，但要说清楚跳过的后果 */
  function whyMember() {
    return '<p class="hint" id="ob-why-member">' + NS.tx("member.access.whyMember") + "</p>";
  }
  function skipMember(x, res) {
    S.skipMember = true;
    post("/api/settings", { skipped_member: true }).catch(function () { /* 记不上也不挡：只影响下次打开要不要接着上岗 */ });
    x.close();
    res();
  }
  NS.skipMember = skipMember;
  function stationsDef() { return api("/api/stations_def").then(function (r) { return r.data.stations || []; }); }
  NS.stationsDef = stationsDef;
  function nextMemberName(items) {
    var letters = "ABCDEF".split("");
    var base = NS.defaultMemberBase();
    for (var i = 0; i < letters.length; i++) {
      var id = base + letters[i];
      if (!items.some(function (s) { return s.id === id; })) { return id; }
    }
    return base + (letters.length + 1);
  }

  /* ---------- 招募打工猫猫 ---------- */
  function stepRecruitMember() {
    return stationsDef().then(function (items) {
      var dflt = String(dget("member_name", nextMemberName(items)));
      var used = NS.usedCats(items, null);                     /* 别和已有工位撞底猫 */
      var no = num(dget("member_cat", 0) || NS.randomCat(used));
      var look = { cat: no, acc: dget("member_acc", {}) };
      S.memberLook = look;
      S.memberName = dflt;
      return new Promise(function (res) {
        var spec = { no: no, look: look };
        var w = win({
          title: "招募打工猫猫",
          titleKey: "member.recruit.title",
          body: '<div class="grid2">' +
            catCard(no, '<div class="adv-acc"><button type="button" class="pxb small" id="ob-acc">' +
              esc(NS.tx("member.recruit.acc")) + "</button></div>") +
            '<div class="card"><label class="lb" for="ob-member-name">' + esc(NS.tx("member.recruit.nameLabel")) + "</label>" +
            '<input id="ob-member-name" type="text" maxlength="24" value="' + esc(dflt) + '">' +
            '<p class="hint">' + esc(NS.tx("member.recruit.nameHint", { name: dflt })) + "</p>" +
            '<div class="msg hide" id="ob-member-msg"></div></div></div>' + whyMember(),
          buttons: [{
            text: NS.tx("common.next"), main: true, on: function (x) {
              var v = (x.$("#ob-member-name").value || "").trim();
              if (!v) { x.msg("#ob-member-msg", "fail", NS.tx("member.recruit.nameEmpty")); return; }
              if (items.some(function (s) { return s.id === v; })) {
                x.msg("#ob-member-msg", "fail", NS.tx("member.recruit.nameTaken", { name: esc(v) }));
                return;
              }
              S.memberName = v;
              draft({ member_name: v, member_cat: spec.no, member_acc: spec.look.acc });
              x.close();
              res();
            }
          }, { text: NS.tx("common.later"), small: true, on: function (x) { skipMember(x, res); } }]
        });
        wireCat(w, spec, function (s) { draft({ member_cat: s.no }); });
        w.$("#ob-acc").onclick = function () {         /* 换一套配饰：重新随机 0–3 件 */
          spec.look.acc = NS.randomAcc();
          wireCat(w, spec, null);
          draft({ member_acc: spec.look.acc });
        };
      });
    });
  }

  /* ---------- 打工猫接入方式 ---------- */
  function stepMemberAccess() {
    var mode = String(dget("m_mode", "pi"));
    return new Promise(function (res) {
      var w = win({
        title: "打工猫接入方式",
        titleKey: "member.access.title",
        body: '<div class="pick2">' +
          '<div class="card" id="ob-m-pi"><h3>' + esc(NS.tx("member.access.modePi")) + "</h3>" +
          '<p class="lb">' + esc(NS.tx("member.access.modePiDesc")) + "</p></div>" +
          '<div class="card" id="ob-m-sched"><h3>' + esc(NS.tx("member.access.modeSched")) + "</h3>" +
          '<p class="lb">' + esc(NS.tx("member.access.modeSchedDesc")) + "</p></div></div>" +
          '<div class="sub3" id="ob-pi-box"></div><div class="sub3 hide" id="ob-sched-box"></div>' +
          '<div class="msg hide" id="ob-m-msg"></div>',
        buttons: [{
          text: NS.tx("member.access.doneBtn"), main: true, on: function (x, btn) {
            if (!x._ready) {
              x.msg("#ob-m-msg", "fail", NS.tx("member.access.readyMsg"));
              return;
            }
            btn.disabled = true;
            saveMember(x).then(function (ok) {
              btn.disabled = false;
              if (!ok) { return; }
              x.close();
              res();
            });
          }
        }, { text: NS.tx("common.later"), small: true, on: function (x) { skipMember(x, res); } }]
      });
      mountPiBox(w);
      mountSchedBox(w, mode);
      w.$("#ob-m-pi").onclick = function () { pickMode(w, "pi"); };
      w.$("#ob-m-sched").onclick = function () { pickMode(w, "sched"); };
      pickMode(w, mode);
    });
  }
  function pickMode(w, mode) {
    w.$("#ob-m-pi").classList.toggle("sel", mode === "pi");
    w.$("#ob-m-sched").classList.toggle("sel", mode === "sched");
    w.$("#ob-pi-box").classList.toggle("hide", mode !== "pi");
    w.$("#ob-sched-box").classList.toggle("hide", mode !== "sched");
    draft({ m_mode: mode });
    if (mode === "sched") { showSched(w); } else { loadAccts(w, ""); }   /* 每次切回来都重读：可能刚在账号页加了一个 */
  }

  /* ---------- 用 API key 自动跑：先选账号，再选模型（清单跟着账号的平台走）。key 在账号上，这里不填 ---------- */
  var acctList = [];        /* 已有账号（不带 key） */
  var platList = [];        /* 模型平台清单（每个平台带自己的模型） */

  function mountPiBox(w) {
    var box = w.$("#ob-pi-box");
    box.innerHTML = '<div class="card">' +
      '<div class="frow"><label class="lb" for="ob-acct">' + esc(NS.tx("member.access.acctLabel")) + "</label>" +
      '<select id="ob-acct"></select> ' +
      '<button type="button" class="pxb small" id="ob-acct-new">' + esc(NS.tx("member.access.acctNew")) + "</button></div>" +
      '<div class="frow"><label class="lb" for="ob-model">' + esc(NS.tx("member.access.modelLabel")) + "</label>" +
      '<span id="ob-model-box"></span></div>' +
      '<div class="msg hide" id="ob-pi-test"></div>' +
      '<div style="margin-top:8px"><button type="button" class="pxb main" id="ob-pi-test-btn">' +
      esc(NS.tx("member.access.test")) + "</button></div></div>";
    w.$("#ob-acct").onchange = function () { pickAcct(w, this.value); };
    w.$("#ob-acct-new").onclick = function () { addAcct(w); };
    w.$("#ob-pi-test-btn").onclick = function () { testPi(w); };
  }
  /* 已有账号列进下拉；一个都没有就提示先加一个（不自动弹小窗：想用会话模式的人不用先关它） */
  function loadAccts(w, pick) {
    return api("/api/accounts").then(function (r) {
      acctList = (r.data && r.data.accounts) || [];
      var sel = w.$("#ob-acct");
      sel.innerHTML = acctList.map(function (a) {
        return '<option value="' + esc(a.id) + '">' + esc(a.label || a.id) + "</option>";
      }).join("");
      if (!acctList.length) {
        w.$("#ob-model-box").innerHTML = "";
        w.msg("#ob-pi-test", "fail", NS.tx("member.access.acctNone"));
        return;
      }
      var cur = pick || String(dget("m_acct", ""));
      sel.value = acctList.some(function (a) { return a.id === cur; }) ? cur : acctList[0].id;
      pickAcct(w, sel.value);
    });
  }
  function curAcct(w) {
    var id = w.$("#ob-acct") ? w.$("#ob-acct").value : "";
    return acctList.filter(function (a) { return a.id === id; })[0] || null;
  }
  function curModel(w) { return w.$("#ob-model") ? String(w.$("#ob-model").value || "").trim() : ""; }
  function modelInfo(a, id) {
    var plat = platList.filter(function (p) { return a && p.id === (a.provider_id || ""); })[0];
    return ((plat && plat.models) || []).filter(function (m) { return m.id === id; })[0] || null;
  }
  function pickAcct(w, id) {
    var a = acctList.filter(function (x) { return x.id === id; })[0];
    if (!a) { return; }
    draft({ m_acct: id });
    w.msg("#ob-pi-test", "", "");
    loadPlats().then(function () { fillModels(w, a); });
  }
  function loadPlats() {
    if (platList.length) { return Promise.resolve(platList); }
    return api("/api/providers").then(function (r) {
      platList = (r.data && r.data.providers) || [];
      return platList;
    });
  }
  /* 模型下拉照账号的平台；平台不在清单里（自己填的地址）就手填模型名 */
  function fillModels(w, a) {
    var box = w.$("#ob-model-box");
    var plat = platList.filter(function (p) { return p.id === (a.provider_id || ""); })[0];
    var models = (plat && plat.models) || [];
    var cur = String(dget("m_model", ""));
    if (models.length) {
      box.innerHTML = '<select id="ob-model">' + models.map(function (m) {
        return '<option value="' + esc(m.id) + '">' + esc(m.name || m.id) + "</option>";
      }).join("") + "</select>";
      w.$("#ob-model").value = models.some(function (m) { return m.id === cur; }) ? cur : models[0].id;
    } else {
      box.innerHTML = '<input id="ob-model" type="text" value="' + esc(cur) + '">';
    }
    w.$("#ob-model").onchange = function () { draft({ m_model: curModel(w) }); };
    draft({ m_model: curModel(w) });
  }
  /* 新加一个账号：弹加账号小窗，存好了就选上它 */
  function addAcct(w) {
    if (!window.BXAcctDialog) { return; }
    window.BXAcctDialog.open({ onSaved: function (acct) { loadAccts(w, (acct && acct.id) || ""); } });
  }
  /* 测试连接：拿账号的 key 试一次（key 不出核心） */
  function testPi(w) {
    var a = curAcct(w), model = curModel(w);
    if (!a) { w.msg("#ob-pi-test", "fail", NS.tx("member.access.needAcct")); return; }
    if (!model) { w.msg("#ob-pi-test", "fail", NS.tx("member.access.needModel")); return; }
    w.msg("#ob-pi-test", "wait", NS.tx("member.access.testing"));
    post("/api/accounts/check", { id: a.id, model: model }).then(function (r) {
      var d = r.data || {};
      if (d.ok) {
        w.msg("#ob-pi-test", "ok", NS.tx("member.access.connected", { model: esc(model) }));
        readyUp(w);
      } else if (d.state === "unreachable") {
        /* 连不上不算加不了：先加进来，派给它的任务会等接口通了再开工 */
        w.msg("#ob-pi-test", "fail", NS.tx("member.access.unreachable", { host: esc(a.base_url || "") }));
        readyUp(w);
      } else {
        w.msg("#ob-pi-test", "fail", NS.tx("member.access.connFail", { why: whyText(d.state) }));
      }
    }).catch(function (e) {
      w.msg("#ob-pi-test", "fail", esc(String(e)));
    });
  }
  function whyText(state) {
    var k = { auth: "whyAuth", quota: "whyQuota", busy: "whyBusy", route: "whyRoute" }[state] || "whyUnknown";
    return NS.tx("member.access." + k);
  }
  /* 存帮手：地址、接口类型、额度都照账号，上下文长度照清单里这个模型 */
  function piStation(w) {
    var a = curAcct(w), model = curModel(w), m = modelInfo(a, model);
    var st = memberStation();
    st.account = a.id;
    st.pi = { base_url: a.base_url, api: a.api || "anthropic-messages", model: model, model_id: model,
              context_window: num(m && m.context, 200000), max_tokens: num(m && m.output, 32000) };
    if (a.provider_id) { st.pi.provider_id = a.provider_id; }
    if (m && m.reasoning != null) { st.pi.reasoning = !!m.reasoning; }
    st.quota = a.quota || { mode: "off" };
    return st;
  }
  function memberStation() {
    return { id: S.memberName || NS.defaultMemberBase() + "A", role: "member", client: "pi",
      runner: "once", enabled: true, look: S.memberLook, lang: NS.lang() };
  }
  function readyUp(w) {
    w._ready = true;
    w.msg("#ob-m-msg", "ok", NS.tx("member.access.ready"));
  }
  function mountSchedBox(w, mode) {
    var box = w.$("#ob-sched-box");
    box.innerHTML =
      '<div class="card"><h3>' + esc(NS.tx("member.access.schedTitle")) + "</h3>" +
      '<label class="lb" for="ob-every">' + esc(NS.tx("member.access.schedEvery")) + "</label>" +
      '<input id="ob-every" type="number" min="5" value="' + esc(dget("m_every", 30)) + '">' +
      '<div class="msg hide" id="ob-sched-test"></div>' +
      '<div style="margin-top:8px"><button type="button" class="pxb main" id="ob-sched-test-btn">' +
      esc(NS.tx("member.access.test")) + "</button> " +
      '<button type="button" class="pxb small" id="ob-sched-help">' + esc(NS.tx("member.access.seeGuide")) + "</button></div>" +
      '<div class="card hide" id="ob-sched-guide" style="margin-top:10px">' +
      '<div class="lb">' + esc(NS.tx("member.access.schedPath")) + '</div><pre id="ob-sched-path"></pre>' +
      '<button type="button" class="pxb small" id="ob-copy-path">' + esc(NS.tx("member.access.copyPath")) + "</button>" +
      '<div class="lb" style="margin-top:10px">' + esc(NS.tx("member.access.schedPrompt")) + '</div><pre id="ob-sched-prompt"></pre>' +
      '<button type="button" class="pxb small" id="ob-copy-sched">' + esc(NS.tx("member.access.copyPrompt")) + "</button>" +
      '<ol id="ob-sched-steps" class="hint"></ol></div>' +
      '<p class="hint">' + esc(NS.tx("member.access.schedHint")) + "</p></div>";
    box.querySelector("#ob-every").onchange = function () { draft({ m_every: num(this.value, 30) }); };
    box.querySelector("#ob-sched-test-btn").onclick = function () { testSched(w); };
    box.querySelector("#ob-sched-help").onclick = function () { showSched(w); };
    box.querySelector("#ob-copy-path").onclick = function () { NS.copyText(box.querySelector("#ob-sched-path").textContent, this); };
    box.querySelector("#ob-copy-sched").onclick = function () { NS.copyText(box.querySelector("#ob-sched-prompt").textContent, this); };
    if (mode === "sched") { showSched(w); }
  }
  function showSched(w) {
    var box = w.$("#ob-sched-box");
    return api("/api/summon/" + encodeURIComponent(S.memberName) + NS.langParam()).then(function (r) {
      var d = r.data || {};
      box.querySelector("#ob-sched-path").textContent = d.exchange_dir || NS.tx("member.access.schedNoPath");
      box.querySelector("#ob-sched-prompt").textContent = d.prompt || NS.tx("member.access.schedNoPrompt");
      box.querySelector("#ob-sched-steps").innerHTML = (d.steps || []).map(function (s) { return "<li>" + esc(s) + "</li>"; }).join("");
      box.querySelector("#ob-sched-guide").classList.remove("hide");
    });
  }
  function schedStation(every) {
    return { id: S.memberName || NS.defaultMemberBase() + "A", role: "member", client: "", runner: "scheduled", enabled: true,
             look: S.memberLook, lang: NS.lang(), runner_args: { every_min: every } };
  }
  function testSched(w) {
    var every = Math.max(5, num(w.$("#ob-every").value, 30));
    draft({ m_every: every, m_mode: "sched" });
    w.msg("#ob-sched-test", "wait", NS.tx("member.access.schedTesting"));
    post("/api/stations", schedStation(every)).then(function (r) {
      if (!r.ok || !r.data.ok) {
        w.msg("#ob-sched-test", "fail", NS.tx("member.access.saveFail",
          { why: esc((r.data.errors || [r.data.text || NS.tx("member.access.unknownWhy")]).join("；")) }));
        return;
      }
      return api("/api/stations").then(function (b) {
        var row = null;
        (b.data.stations || []).forEach(function (s) { if (s.id === S.memberName) { row = s; } });
        if (row && (row.last_scheduled_at || row.word_code === "on_duty_sched" || row.word_code === "running")) {
          w.msg("#ob-sched-test", "ok", NS.tx("member.access.schedOk", { state: esc(row.word) }));
          readyUp(w);
        } else {
          w.msg("#ob-sched-test", "wait", NS.tx("member.access.schedWait",
            { state: esc(row ? row.word : NS.tx("member.access.notFound")) }));
        }
        showSched(w);
      });
    });
  }
  function saveMember(w) {
    var mode = String(dget("m_mode", "pi"));
    if (mode !== "sched" && !curAcct(w)) {
      w.msg("#ob-m-msg", "fail", NS.tx("member.access.needAcct"));
      return Promise.resolve(false);
    }
    var st = mode === "sched" ? schedStation(Math.max(5, num(w.$("#ob-every").value, 30))) : piStation(w);
    return post("/api/stations", st).then(function (r) {
      if (!r.ok || !r.data.ok) {
        w.msg("#ob-m-msg", "fail", NS.tx("member.access.saveFail",
          { why: esc((r.data.errors || [r.data.text || NS.tx("member.access.unknownWhy")]).join("；")) }));
        return false;
      }
      S.memberSlot = (r.data.station || {}).slot || S.memberSlot;
      draft({ member_slot: S.memberSlot });
      NS.fillScene();
      return true;
    });
  }

  NS.stepRecruitMember = stepRecruitMember;
  NS.stepMemberAccess = stepMemberAccess;
})();
