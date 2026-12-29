"""模型平台账号：一个接口地址加一把 key，好几个帮手可以用同一个。

帮手（stations.json）照旧存着自己的地址、接口类型、模型和额度设置（派活、查额度、拼 models.json 都不用改，
退回 0.6 也能用），只多一个 account 字段指向账号；key 只存在账号上（secrets.json 的 accounts 下）。
0.6 按帮手存的那份 key 留着不删：退回旧版还能用，新版读 key 先看账号。
"""
from __future__ import annotations

import hashlib
import secrets
import urllib.parse

from . import config, i18n

FILE = "accounts.json"
SHARED = ("base_url", "api", "provider_id")        # 账号上的接口设置，用这个账号的帮手照抄


def _norm_url(url) -> str:
    return str(url or "").strip().rstrip("/").lower()


def load() -> list[dict]:
    doc = config._read_json(config.DATA / FILE, None) or {}
    items = doc.get("accounts") if isinstance(doc, dict) else None
    return [a for a in (items or []) if isinstance(a, dict) and a.get("id")]


def save(items: list[dict]) -> None:
    config._write_json(config.DATA / FILE, {"version": 1, "accounts": list(items)})


def get(aid: str) -> dict | None:
    return next((a for a in load() if a.get("id") == aid), None)


def key_of(aid: str) -> str | None:
    v = ((config.secrets().get("accounts") or {}).get(str(aid)) or {}).get("api_key")
    return str(v) if v else None


def key_tail(aid: str) -> str:
    """key 的后四位：页面认「这把 key 是那把」用；key 原文永远不出核心。"""
    k = key_of(aid) or ""
    return k[-4:] if k else ""


def _model_for(base_url: str, api: str, provider_id: str) -> str:
    """测连接用哪个模型：先看这个平台的清单，再看 Pi 自己的清单（自己填地址的平台也能测）。"""
    from . import providers
    p = providers.load().get(str(provider_id or "")) or {}
    models = p.get("models") or []
    if models:
        return str(models[0].get("id") or "")
    try:
        from . import pi_catalog
        url = pi_catalog.base_url(base_url, api)
        for m in pi_catalog.load():
            if pi_catalog.base_url(m.get("baseUrl") or "", m.get("api") or "") == url:
                return str(m.get("id") or "")
    except Exception:  # noqa: BLE001 - 猜不到就猜不到，测连接会自己说缺什么
        return ""
    return ""


def _helper_model(aid: str) -> str:
    """用这个账号的帮手手上的模型（账号没记平台时用）。"""
    for st in config.stations():
        if str(st.get("account") or "") == str(aid):
            model = str((st.get("pi") or {}).get("model") or "")
            if model:
                return model
    return ""


def check(body: dict) -> dict:
    """测一把 key 通不通：{id} 测已存的账号，或 {base_url, api, provider_id, api_key, model?} 测还没存的。
    model 不给就用这个平台清单里第一个模型。回 {ok, state, text}：
    state 是 ok/limited/auth/quota/busy/unreachable/route/unknown 那一套（跟 /api/pi/check 一样）。"""
    from .runners.pi import PiOnceRunner
    lg = i18n.lang()
    aid = str(body.get("id") or "").strip()
    if aid:
        acct = get(aid)
        if acct is None:
            raise KeyError(aid)
        base_url = str(acct.get("base_url") or "")
        api = str(acct.get("api") or "")
        pid = str(acct.get("provider_id") or "")
        key = key_of(aid) or ""
    else:
        base_url = str(body.get("base_url") or "")
        api = str(body.get("api") or "")
        pid = str(body.get("provider_id") or "")
        key = str(body.get("api_key") or "")
    model = str(body.get("model") or "") or (_helper_model(aid) if aid else "") or _model_for(base_url, api, pid)
    if not key:
        return {"ok": False, "state": "auth", "text": i18n.t("api.acct_check_nokey", lg)}
    if not (base_url and api and model):
        return {"ok": False, "state": "route", "text": i18n.t("api.acct_check_missing", lg)}
    st = {"id": "acct-check-" + secrets.token_hex(4), "role": "member", "client": "pi", "runner": "once",
          "enabled": True, "pi": {"base_url": base_url, "api": api, "model": model,
                                  "context_window": 200000, "max_tokens": 32000}}
    if pid:
        st["pi"]["provider_id"] = pid
    runner = PiOnceRunner(st, mem_key=key, probe=True)
    state, text = runner.live_probe()
    text = str(text or "").replace(key, "***")        # 回话里不带 key
    return {"ok": state in ("ok", "limited"), "state": state, "text": text}


def set_key(aid: str, api_key: str | None) -> None:
    with config._WRITE_LOCK:
        doc = config.secrets()
        acc = doc.setdefault("accounts", {})
        if api_key:
            acc[str(aid)] = {"api_key": str(api_key)}
        else:
            acc.pop(str(aid), None)
        config._write_json(config.DATA / "secrets.json", doc)


def users(aid: str, stations: list[dict] | None = None) -> list[str]:
    return [str(s.get("id")) for s in (stations if stations is not None else config.stations()) if s.get("account") == aid]


def apply(st: dict, acct: dict) -> dict:
    """帮手照抄账号的接口设置和额度设置（模型是帮手自己选的，不动）。"""
    pi = dict(st.get("pi") or {})
    pi.update({k: acct[k] for k in SHARED if acct.get(k)})
    return dict(st, account=acct["id"], pi=pi, quota=dict(acct.get("quota") or {"mode": "off"}))


def _set_legacy(sid: str, api_key: str) -> None:
    with config._WRITE_LOCK:
        doc = config.secrets()
        doc["stations"][str(sid)] = {"api_key": str(api_key)}
        config._write_json(config.DATA / "secrets.json", doc)


def keep_or_leave(st: dict, old: dict | None) -> dict:
    """帮手表单存回来时：表单选了账号就照账号；没带 account、地址也没变就留在原账号；
    表单明说「新账号」（account 为空串）或地址改了就离开账号，key 抄回它自己名下（跟 0.6 一样 key 跟着帮手走），
    之后存的新 key 只算它自己的，migrate() 再按「地址 + key」归组。"""
    if st.get("role") != "member" or st.get("client") != "pi":
        return {k: v for k, v in st.items() if k != "account"}
    if st.get("account"):
        acct = get(str(st["account"]))
        if acct is None:
            raise KeyError(str(st["account"]))
        q = st.get("quota")
        same = (old or {}).get("account") == acct["id"]        # 换账号时表单里的额度设置是旧账号的，不算改
        if same and isinstance(q, dict) and q and q != (acct.get("quota") or {}):
            # 额度按账号算：在帮手表单上改额度查询，就是改这个账号的（存完 resync() 让同账号的帮手跟上）
            acct = dict(acct, quota=dict(q))
            save([acct if a.get("id") == acct["id"] else a for a in load()])
        return apply(st, acct)
    aid = str((old or {}).get("account") or "")
    acct = get(aid) if aid else None
    if acct is None:
        return {k: v for k, v in st.items() if k != "account"}
    # 表单明说「新账号」（account 是空串），或者地址改了：离开原账号
    leave = "account" in st or _norm_url((st.get("pi") or {}).get("base_url")) != _norm_url(acct.get("base_url"))
    if not leave:
        return dict(st, account=aid)
    k = key_of(aid)
    if k:
        _set_legacy(str(st.get("id")), k)
    return {k2: v for k2, v in st.items() if k2 != "account"}


def resync(aid: str) -> None:
    """用这个账号的帮手照账号的接口设置和额度设置再抄一遍（账号刚改过）。"""
    acct = get(aid)
    if acct is None:
        return
    with config._WRITE_LOCK:
        items = config.stations()
        if any(s.get("account") == aid for s in items):
            config.save_stations([apply(s, acct) if s.get("account") == aid else s for s in items])


def view(stations: list[dict] | None = None) -> list[dict]:
    """给页面的账号清单：不带 key，只说有没有、key 后四位、谁在用。"""
    items = stations if stations is not None else config.stations()
    return [dict(a, has_key=bool(key_of(a["id"])), key_tail=key_tail(a["id"]),
                 users=users(a["id"], items)) for a in load()]


def upsert(body: dict) -> dict:
    """新建或改一个账号。改了接口设置 / 额度设置，用它的帮手跟着改；给了 key 就换 key（同账号的帮手下一个任务就用新的）。
    返回 {"account": ..., "users": [...]}；不合法抛 ValueError（给页面的话）。"""
    aid = str(body.get("id") or "").strip()
    with config._WRITE_LOCK:
        accts = load()
        old = next((a for a in accts if a.get("id") == aid), None) if aid else None
        if aid and old is None:
            raise KeyError(aid)
        base = _norm_url(body.get("base_url") or (old or {}).get("base_url"))
        if not base.startswith(("http://", "https://")):
            raise ValueError("base_url")
        key = str(body.get("api_key") or "").strip()
        if "\n" in key or "\r" in key:
            raise ValueError("api_key")
        if old is None:
            if not key:
                raise ValueError("api_key")
            aid = _new_id(body.get("base_url"), key, {a["id"] for a in accts})
        acct = {"id": aid,
                "label": str(body.get("label") or (old or {}).get("label") or "").strip()[:40] or aid,
                "base_url": str(body.get("base_url") or (old or {}).get("base_url") or "").strip().rstrip("/"),
                **{k: str(body.get(k) or (old or {}).get(k) or "") for k in ("api", "provider_id") if body.get(k) or (old or {}).get(k)},
                "quota": dict(body.get("quota") or (old or {}).get("quota") or {"mode": "off"})}
        accts = [a for a in accts if a.get("id") != aid] + [acct]
        save(accts)
        if key:
            set_key(aid, key)
        items = config.stations()
        names = users(aid, items)
        if names:
            config.save_stations([apply(s, acct) if s.get("account") == aid else s for s in items])
    return {"account": acct, "users": names}


def delete(aid: str) -> list[str]:
    """删账号和它的 key。还有帮手在用就不删，返回这些帮手的名字（空列表 = 删掉了）。"""
    with config._WRITE_LOCK:
        names = users(aid)
        if names:
            return names
        save([a for a in load() if a.get("id") != aid])
        set_key(aid, None)
    return []


def _new_id(base_url: str, key: str, taken: set[str]) -> str:
    # 只用「地址 + key」的哈希前几位：同一把 key 升级几次都是同一个号；key 原文不进文件名也不进 id
    h = hashlib.sha256(("%s\0%s" % (_norm_url(base_url), key)).encode("utf-8")).hexdigest()
    n = 8
    while "acc-" + h[:n] in taken:
        n += 2
    return "acc-" + h[:n]


def _label(st: dict) -> str:
    pi = st.get("pi") or {}
    pid = str(pi.get("provider_id") or "")
    try:
        from . import providers
        name = str((providers.load().get(pid) or {}).get("name") or "")
    except Exception:  # noqa: BLE001 - 服务商清单读不到就用主机名
        name = ""
    return name or urllib.parse.urlparse(str(pi.get("base_url") or "")).hostname or pid or "?"


def migrate() -> bool:
    """0.6 → 0.7：按帮手存的 key 合成账号（同一个「接口地址 + key」算一个）。已经有账号的帮手不动。
    没有 key 的帮手不建账号。返回有没有改过。启动时调一次，重复调用不会多建。"""
    with config._WRITE_LOCK:
        items = config.stations()
        accts = load()
        legacy = config.secrets().get("stations") or {}
        by_sig = {}
        for a in accts:
            k = key_of(a["id"])
            if k:
                by_sig[(_norm_url(a.get("base_url")), k)] = a["id"]
        changed = False
        for st in items:
            if st.get("role") != "member" or st.get("client") != "pi" or st.get("account"):
                continue
            key = str((legacy.get(str(st.get("id"))) or {}).get("api_key") or "")
            pi = st.get("pi") or {}
            if not key or not pi.get("base_url"):
                continue
            sig = (_norm_url(pi.get("base_url")), key)
            aid = by_sig.get(sig)
            if aid is None:
                aid = _new_id(pi["base_url"], key, {a["id"] for a in accts})
                accts.append({"id": aid, "label": _label(st), **{k: pi.get(k) for k in SHARED if pi.get(k)},
                              "quota": dict(st.get("quota") or {"mode": "off"})})
                set_key(aid, key)
                by_sig[sig] = aid
            st["account"] = aid
            changed = True
        if changed:
            save(accts)
            config.save_stations(items)
        return changed
