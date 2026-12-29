"""编程软件起的那个小进程（stdio）：盒子自带的 node + boxbox-mcp.js，放在不随版本变的目录里。

装进编程软件的命令写的是这个固定目录，所以升级盒子不用重装；编程软件开着时会占着 node.exe，
已经在的 node.exe 就不换（转发脚本用不着新 node）。脚本很小、不被占，每次启动对一遍，不一样就换。
"""
from __future__ import annotations

import os
import pathlib
import shutil

from . import pi_config

SCRIPT = pathlib.Path(__file__).with_name("boxbox-mcp.js")
NODE = "node.exe" if os.name == "nt" else "node"


def home() -> pathlib.Path:
    """固定目录：%LOCALAPPDATA%\\agentboxbox\\bin。BOXBOX_LAUNCHER_DIR 可以改（测试用）。"""
    if os.environ.get("BOXBOX_LAUNCHER_DIR"):
        return pathlib.Path(os.environ["BOXBOX_LAUNCHER_DIR"])
    base = os.environ.get("LOCALAPPDATA") or str(pathlib.Path.home() / "AppData" / "Local")
    return pathlib.Path(base) / "agentboxbox" / "bin"


def _put(src: pathlib.Path, dst: pathlib.Path) -> None:
    tmp = dst.with_name(dst.name + ".new")
    shutil.copyfile(src, tmp)
    os.replace(tmp, dst)          # 先写好再换名：编程软件正好在起它时不会读到半个文件


def install() -> bool:
    """exe 起来时调。跑源码（没有自带 node）时什么都不做，命令里直接用找得到的 node 和仓库里的脚本。"""
    src = pi_config.bundled_dir()
    if src is None:
        return False
    d = home()
    try:
        d.mkdir(parents=True, exist_ok=True)
        if not (d / NODE).is_file():
            _put(src / NODE, d / NODE)
        js = d / SCRIPT.name
        if not js.is_file() or js.read_bytes() != SCRIPT.read_bytes():
            _put(SCRIPT, js)
    except OSError:
        return False              # 装不上就照旧给能用的命令（command() 会回落），下次启动再试
    return True


def command() -> tuple[str, str] | None:
    """装进编程软件的 (node, 脚本)。exe 一律给固定目录（还在拷也一样：自带的那份在临时目录里，退出就没了）；
    跑源码时固定目录里没有，就用找得到的 node + 包里的脚本；都没有返回 None。"""
    d = home()
    if pi_config.bundled_dir() is not None or ((d / NODE).is_file() and (d / SCRIPT.name).is_file()):
        return str(d / NODE), str(d / SCRIPT.name)
    node = pi_config.runtime().get("node")
    return (str(node), str(SCRIPT)) if node else None
