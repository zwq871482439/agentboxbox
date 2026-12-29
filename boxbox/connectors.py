"""客户端连接器：告诉各 agent 客户端怎么连上 boxbox。

0.7 起 Cursor / Claude Code / Codex（connectors.json 里 transport=stdio）的条目写 command：起盒子的 stdio 小进程
（launcher.py：自带 node + boxbox-mcp.js，放在不随版本变的目录）。这几家的 url 条目断过一次就不重连，
盒子退出再开要重启编程软件；小进程一直在，盒子回来下一次调用就能用。
只能手贴片段的客户端（transport=http）照旧只写 `http://127.0.0.1:<端口>/mcp?station=<工位>`。

盒子不替用户改 AI 软件的配置：写配置文件这条路（install）已经删掉，
上岗改成用户自己复制条目。本模块现在只做两件事（§17.2「登记」）：
查条目（status）、给手动粘贴片段（snippet）。

仅标准库。不打印、不联网；只有 cursor_boxbox_disabled() 读 APPDATA 找 Cursor 的设置库（只读）。
"""

import base64
import json
import tomllib
import urllib.parse
from pathlib import Path

from . import i18n, launcher

_DATA_FILE = Path(__file__).with_name("connectors.json")
DEFAULT_CORE = "http://127.0.0.1:8878"


def load() -> dict:
    """读 connectors.json，返回 {客户端键: 条目}。"""
    return json.loads(_DATA_FILE.read_text(encoding="utf-8"))


def hint_text(client: str, field: str, lang: str | None = None) -> str:
    """界面上给用户看的那句提示（贴到哪个聊天框、菜单叫什么）：按语言给。

    词表里有就用词表里的（带 {app} 占位符的填上客户端名），没有就回落 connectors.json 里那份。
    """
    lg = lang or i18n.lang()
    entry = load().get(client) or {}
    label = entry.get("label") or client
    if field == "chat_box":
        if client == "cursor":
            key = "conn.cursor.chat"
        elif client in ("claude-code", "codex"):
            key = "conn.terminal.chat"
        else:
            key = "conn.app.chat"
    elif field == "menu":
        key = {"cursor": "conn.cursor.menu", "claude-code": "conn.terminal.menu",
               "codex": "conn.codex.menu"}.get(client, "conn.app.menu")
    else:
        return ""
    text = i18n.t(key, lg, app=label)
    if text != key:
        return text
    return str(entry.get(field) or "")


def mcp_url(station: str, core_url: str) -> str:
    return "%s/mcp?station=%s" % (core_url.rstrip("/"), urllib.parse.quote(station, safe=""))


def bridge_argv(station: str, core_url: str) -> list[str] | None:
    """起小进程的整条命令：node、脚本、名字，端口不是默认的再带上盒子地址。找不到 node 返回 None。"""
    cmd = launcher.command()
    if cmd is None:
        return None
    core = core_url.rstrip("/")
    return [cmd[0], cmd[1], station] + ([] if core == DEFAULT_CORE else [core])


def _stdio(client: str | None, station: str, core_url: str) -> list[str] | None:
    conf = (load().get(client) or {}) if client else {}
    return bridge_argv(station, core_url) if conf.get("transport") == "stdio" else None


def server_entry(station: str, core_url: str, client: str | None = None) -> dict:
    """这家客户端的 boxbox 条目：能起小进程的写 command + args，其余只写网址（+ http_entry 里的额外键）。"""
    conf = (load().get(client) or {}) if client else {}
    argv = _stdio(client, station, core_url)
    if argv:
        return dict(conf.get("stdio_entry") or {}, command=argv[0], args=argv[1:])
    return dict(conf.get("http_entry") or {}, url=mcp_url(station, core_url))


def resolve_path(client: str, project_dir: str | None, home: str | None = None) -> Path | None:
    """把 connectors.json 里的 config_path 模板（`~`、`{project}` 占位）落成实际路径。

    GUI 客户端 config_path 为 null → 返回 None。
    cursor 没给 project_dir 时回落到全局 ~/.cursor/mcp.json。
    """
    entry = load()[client]
    template = entry.get("config_path")
    home = str(home) if home is not None else str(Path.home())
    if template is None:
        return None
    if "{project}" in template:
        if project_dir is not None:
            template = template.replace("{project}", str(project_dir))
        elif entry.get("config_path_global"):
            template = entry["config_path_global"]
        else:
            return None
    if template.startswith("~"):
        template = home + template[1:]
    return Path(template)


def _read_entry(path: Path, fmt: str) -> dict | None:
    """从配置文件里取出 boxbox 条目（没有或文件解析失败都返回 None）。"""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None
    try:
        if fmt == "toml":
            return tomllib.loads(text).get("mcp_servers", {}).get("boxbox")
        return json.loads(text).get("mcpServers", {}).get("boxbox")
    except (ValueError, tomllib.TOMLDecodeError):
        return None


def _servers(path: Path, fmt: str) -> dict:
    """配置文件里的所有 MCP 条目（名字 → 条目）。读不到 / 格式不对 → 空。"""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return {}
    try:
        doc = tomllib.loads(text) if fmt == "toml" else json.loads(text)
    except (ValueError, tomllib.TOMLDecodeError):
        return {}
    if not isinstance(doc, dict):
        return {}
    servers = doc.get("mcp_servers" if fmt == "toml" else "mcpServers") or {}
    return servers if isinstance(servers, dict) else {}


def _is_box_entry(item: dict) -> bool:
    """这条是不是猫猫盒子的：网址指着盒子的 /mcp 端点，或起的是盒子的小进程。
    用户自己配的别的 MCP 服务器不算。"""
    url = str(item.get("url") or "")
    if url:
        p = urllib.parse.urlparse(url)
        host = (p.hostname or "").lower()
        local = host in ("127.0.0.1", "localhost", "::1")
        return local and p.path.rstrip("/").endswith("/mcp") and "station" in urllib.parse.parse_qs(p.query)
    args = [str(a) for a in item.get("args") or []]
    return any(a.endswith(launcher.SCRIPT.name) for a in args)


def box_entries(client: str, path: Path) -> list[dict]:
    """这个配置文件里指着猫猫盒子的条目：[{name, station}]。"""
    entry = load().get(client) or {}
    out = []
    for name, item in _servers(path, str(entry.get("format") or "")).items():
        if not isinstance(item, dict) or not _is_box_entry(item):
            continue
        station = _station_of(item)
        if station:
            out.append({"name": str(name), "station": station})
    return out


def _station_of(entry: dict | None) -> str | None:
    if not entry:
        return None
    if entry.get("url"):
        q = urllib.parse.parse_qs(urllib.parse.urlparse(str(entry["url"])).query)
        return (q.get("station") or [None])[0]
    args = [str(a) for a in entry.get("args") or []]
    if "--station" in args:
        i = args.index("--station")
        if i + 1 < len(args):
            return args[i + 1]
    if len(args) > 1 and args[0].endswith(launcher.SCRIPT.name):      # 小进程：脚本后面第一个就是名字
        return args[1]
    return None


PROJECT_CONFIG = {"cursor": ".cursor/mcp.json", "codex": ".codex/config.toml", "claude-code": ".mcp.json"}


def project_config_path(client: str, root: str) -> Path | None:
    """这个项目里那家的配置文件（第二个起的编程助手装在这里）；没有这家就返回 None。"""
    rel = PROJECT_CONFIG.get(client)
    return Path(str(root)) / rel if rel and root else None


def status_at(client: str, path: Path) -> dict:
    """看一个具体的配置文件里有没有猫猫盒子的条目。"""
    entry = load()[client]
    box_entry = _read_entry(path, entry["format"]) if path.exists() else None
    args = [str(a) for a in (box_entry or {}).get("args") or []] if isinstance(box_entry, dict) else []
    return {
        "client": client,
        "path": str(path),
        "exists": path.exists(),
        "installed": box_entry is not None,
        "station": _station_of(box_entry),
        "command": (box_entry or {}).get("command") if isinstance(box_entry, dict) else None,
        "url": (box_entry or {}).get("url") if isinstance(box_entry, dict) else None,
        "bridge": bool(args) and args[0].endswith(launcher.SCRIPT.name),     # 起的是盒子的小进程，不是 exe 本身
    }


def status(client: str, project_dir: str | None = None, home: str | None = None) -> dict:
    """检查该客户端的配置文件是否存在、是否已有 boxbox 条目。"""
    path = resolve_path(client, project_dir, home)
    if path is None:
        return {"client": client, "path": None, "exists": False, "installed": False, "station": None}
    return status_at(client, path)


def _toml_section(entry: dict) -> str:
    """生成 [mcp_servers.boxbox] 段文本。json.dumps(ensure_ascii=False) 的字符串和字符串数组都是合法 TOML。"""
    if entry.get("command"):
        return ("[mcp_servers.boxbox]\n" + f"command = {json.dumps(entry['command'], ensure_ascii=False)}\n"
                + f"args = {json.dumps(entry.get('args') or [], ensure_ascii=False)}\n")
    return "[mcp_servers.boxbox]\n" + f"url = {json.dumps(entry['url'], ensure_ascii=False)}\n"


def snippet(client: str, station: str, core_url: str) -> str:
    """给人工复制粘贴的片段：JSON 客户端给标准 mcpServers 片段，codex 给 TOML 段。"""
    entry = load()[client]
    if entry["format"] == "toml":
        return _toml_section(server_entry(station, core_url, client))
    return json.dumps(
        {"mcpServers": {"boxbox": server_entry(station, core_url, client)}},
        ensure_ascii=False,
        indent=2,
    )


def setup_cmd(client: str, station: str, core_url: str) -> str:
    """这家客户端的一条安装命令（claude-code / codex 有）：能起小进程就给起小进程的，不然给写网址的。没有就空串。
    只给命令文本，不替用户执行。每一段都加引号：路径里可能有空格，名字可能是中文。"""
    conf = load().get(client) or {}
    argv = _stdio(client, station, core_url)
    if argv and conf.get("install_cmd"):
        return str(conf["install_cmd"]).replace("{argv}", " ".join('"%s"' % a for a in argv))
    tmpl = conf.get("install_cmd_url")
    return str(tmpl).replace("{url}", mcp_url(station, core_url)) if tmpl else ""


def setup_link(client: str, station: str, core_url: str) -> str:
    """一键安装链接（Cursor 有）：config 是 base64(这家的条目 JSON) 再做 URL 编码。没有就空串。"""
    tmpl = (load().get(client) or {}).get("install_link")
    if not tmpl:
        return ""
    payload = json.dumps(server_entry(station, core_url, client), ensure_ascii=False).encode("utf-8")
    return str(tmpl).replace("{config}", urllib.parse.quote(base64.b64encode(payload).decode("ascii"), safe=""))


def project_setup(client: str, station: str, core_url: str, root: str, lang: str | None = None) -> dict:
    """装在这个项目里（第二个起的编程助手用）：这家编程软件在这个项目里打开的对话就连它，别的项目还连原来那个。
    Cursor 和 Codex 给项目里那个配置文件的路径和要加的一段，Claude Code 给在项目目录里跑的命令。盒子不替用户写。"""
    lg = lang or i18n.lang()
    root = str(root or "").rstrip("/\\")
    if client == "claude-code":
        cmd = setup_cmd(client, station, core_url)
        return {"cmd": 'cd "%s"; %s' % (root, cmd)} if cmd else {}
    if client == "cursor":
        return {"path": root + "/.cursor/mcp.json", "snippet": snippet(client, station, core_url),
                "note": i18n.t("conn.project.cursor_note", lg)}
    if client == "codex":
        return {"path": root + "/.codex/config.toml", "snippet": snippet(client, station, core_url),
                "note": i18n.t("conn.project.codex_note", lg)}
    return {}


def old_url(client: str, station: str, core_url: str, project_dir: str | None = None) -> bool:
    """这家客户端里装的还是 0.6 的网址接法（盒子退出再开要重启编程软件），而这一版能换成小进程。只读配置文件。"""
    if not _stdio(client, station, core_url):
        return False
    try:
        st = status(client, project_dir)
    except Exception:  # noqa: BLE001 - 读不了配置就不提醒，不当成出错
        return False
    return bool(st.get("url")) and st.get("station") == station


def dispatch_link(client: str, lang: str | None = None) -> str:
    """「派活」命令链接（Cursor 有）：text 是 URL 编码的一句话，让首领把用户接下来给的活派给帮手。没有就空串。"""
    tmpl = (load().get(client) or {}).get("dispatch_link")
    if not tmpl:
        return ""
    text = i18n.t("conn.cursor.dispatch_text", lang or i18n.lang())
    return str(tmpl).replace("{text}", urllib.parse.quote(text, safe=""))


# 上岗不替用户写任何 AI 软件的配置：核心只给首领一段话，让用户问过首领再自己加。
# 那段话在 i18n 的 leader.mcp_hint 里。


def cursor_state_db(appdata: str | None = None) -> Path | None:
    """Cursor 自己记设置的库（只读用）：%APPDATA%/Cursor/User/globalStorage/state.vscdb。
    BOXBOX_CURSOR_STATE 可以指别的路径（测试用，见 tests/conftest.py）。"""
    import os
    if os.environ.get("BOXBOX_CURSOR_STATE"):
        p = Path(os.environ["BOXBOX_CURSOR_STATE"])
        return p if p.exists() else None
    base = appdata if appdata is not None else os.environ.get("APPDATA")
    if not base:
        return None
    p = Path(base) / "Cursor" / "User" / "globalStorage" / "state.vscdb"
    return p if p.exists() else None


def cursor_boxbox_disabled(db: Path | None = None) -> bool | None:
    """Cursor 是不是把 boxbox 关掉了（设置 → Tools & MCP 里的开关）。开关按名字记，
    关过一次以后重新登记也还是关着，Cursor 根本不连，会话里就没有 boxbox 的工具。
    只读、只查这一个键；读不到（没装 Cursor / 库的格式变了）返回 None，不当成问题。"""
    import sqlite3
    db = db if db is not None else cursor_state_db()
    if db is None:
        return None
    try:
        con = sqlite3.connect("file:%s?mode=ro" % db.as_posix(), uri=True, timeout=2)
        try:
            row = con.execute("SELECT value FROM ItemTable WHERE key = ?", ("cursor/disabledGlobalMcpServers",)).fetchone()
        finally:
            con.close()
    except sqlite3.Error:
        return None
    if not row:
        return False
    raw = row[0].decode("utf-8", "replace") if isinstance(row[0], bytes) else str(row[0])
    try:
        names = json.loads(raw)
    except ValueError:
        return None
    return isinstance(names, list) and "user-boxbox" in names
