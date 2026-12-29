/**
 * 盒子给 Pi 挂的命令护栏：命令真跑之前先看一眼，该拦的直接拦下，并告诉帮手为什么、该怎么改。
 *
 * 规则从环境变量 BOXBOX_GUARD 读（JSON）：{ cwd, roots, home, allow, texts }。
 * 拦下的往 BOXBOX_GUARD_LOG 追加一行 JSON（{ at, kind, command }），写失败不影响拦。
 */

import fs from "node:fs";

const RULE_ENV = "BOXBOX_GUARD";
const LOG_ENV = "BOXBOX_GUARD_LOG";
const STOPPED_ENV = "BOXBOX_GUARD_STOPPED";

const MAX_UNWRAP = 3;   // 包装命令最多拆 3 层

const STOPPED_TEXT = "This command was just stopped by the coding assistant. Don't run it again in this round; "
	+ "if it must run, say why in the report.";

// 各种搜索工具：递归的、路径参数怎么取
const GREP_VALUE_OPTS = ["-e", "-f", "-m", "-A", "-B", "-C", "--regexp", "--file", "--max-count", "--color", "--label",
	"--binary-files", "--include", "--exclude", "--include-dir", "--exclude-dir", "--devices", "--directories",
	"--after-context", "--before-context", "--context", "--line-number"];
const RG_VALUE_OPTS = ["-e", "--regexp", "-g", "--glob", "-t", "--type", "-m", "--max-count", "-A", "-B", "-C", "--context",
	"-M", "--max-depth", "--max-filesize", "--pre", "--pre-glob", "--sort", "--ignore-file", "--replace", "-r",
	"--color", "--colors", "--engine", "--field-context-separator", "--field-match-separator", "--hostname-bin",
	"--dfa-size-limit", "--regex-size-limit", "-j", "--threads", "--type-list", "--binary", "--stop-on-nonmatch"];
const GCI_VALUE_OPTS = ["-path", "-literalpath", "-filter", "-include", "-exclude", "-depth", "-recursedepth"];
const GIT_VALUE_OPTS = ["-c", "--git-dir", "--work-tree", "--namespace", "--exec-path", "--config-env", "--super-prefix"];
const GH_VALUE_OPTS = ["--repo", "-r", "--hostname", "--jq", "--template", "--json", "-t", "--input", "-f"];

/** 命令行切成一段段：&& || ; 和换行分开，引号里的分隔符不算。 */
function splitSegments(command) {
	const out = [];
	let cur = "";
	let quote = null;
	for (let i = 0; i < command.length; i++) {
		const ch = command[i];
		if (quote) {
			cur += ch;
			if (ch === quote) quote = null;
			continue;
		}
		if (ch === '"' || ch === "'") { quote = ch; cur += ch; continue; }
		if (ch === "\n" || ch === ";") { out.push(cur); cur = ""; continue; }
		if ((ch === "&" && command[i + 1] === "&") || (ch === "|" && command[i + 1] === "|")) {
			out.push(cur); cur = ""; i++; continue;
		}
		cur += ch;
	}
	out.push(cur);
	return out.map((s) => s.trim()).filter(Boolean);
}

/** 命令行按空白切成词，记住每个词在原文里的位置（引号里的空格不算分隔）。 */
function wordList(s) {
	const out = [];
	let cur = "", quote = null, has = false, start = 0;
	for (let i = 0; i < s.length; i++) {
		const ch = s[i];
		if (quote) { cur += ch; if (ch === quote) quote = null; continue; }
		if (ch === '"' || ch === "'") { if (!has) start = i; quote = ch; cur += ch; has = true; continue; }
		if (/\s/.test(ch)) {
			if (has) { out.push({ w: cur, start, end: i }); cur = ""; has = false; }
			continue;
		}
		if (!has) start = i;
		cur += ch;
		has = true;
	}
	if (has) out.push({ w: cur, start, end: s.length });
	return out;
}

/** 去掉外面一层引号。 */
function stripQuotes(s) {
	const t = String(s == null ? "" : s).trim();
	if (t.length >= 2 && ((t[0] === '"' && t[t.length - 1] === '"') || (t[0] === "'" && t[t.length - 1] === "'"))) {
		return t.slice(1, -1).trim();
	}
	return t;
}

/**
 * 剥开包装命令：cmd /c "…"、bash -c '…'、pwsh -Command "…" → 里层那条命令。
 * 剥不开返回空串。包装里那条命令要按同样的规则再判一遍，不然能从包装里绕过去。
 */
function unwrap(seg) {
	const s = String(seg == null ? "" : seg).trim();
	const ws = wordList(s);
	if (ws.length < 2) return "";
	const name = cmdName(stripQuotes(ws[0].w));
	const after = (i) => s.slice(ws[i].end).trim();
	if (name === "cmd") {
		if (ws.length > 1 && /^\/{1,2}[ck]$/i.test(ws[1].w)) return stripQuotes(after(1));
		return "";
	}
	if (name === "bash" || name === "sh" || name === "zsh") {
		for (let i = 1; i < ws.length; i++) {
			if (/^-[A-Za-z]*c[A-Za-z]*$/.test(ws[i].w)) {
				const next = ws[i + 1];
				return next ? stripQuotes(next.w) : "";
			}
		}
		return "";
	}
	if (name === "pwsh" || name === "powershell") {
		for (let i = 1; i < ws.length; i++) {
			const w = ws[i].w;
			const inline = /^-command:(.*)$/i.exec(w);
			if (inline) return stripQuotes(inline[1]);
			if (/^-(command|c)$/i.test(w)) return stripQuotes(after(i));
		}
		return "";
	}
	return "";
}

/** 一段切成词：记下哪个词是引号里的（引号里的 "push" 之类不算命令）。 */
function tokenize(seg) {
	const out = [];
	let cur = "";
	let quoted = false;
	let has = false;
	for (let i = 0; i < seg.length; i++) {
		const ch = seg[i];
		if (ch === '"' || ch === "'") {
			let j = i + 1;
			let buf = "";
			while (j < seg.length && seg[j] !== ch) { buf += seg[j]; j++; }
			cur += buf;
			quoted = true;
			has = true;
			i = j;
			continue;
		}
		if (/\s/.test(ch)) {
			if (has) { out.push({ t: cur, q: quoted }); cur = ""; quoted = false; has = false; }
			continue;
		}
		cur += ch;
		has = true;
	}
	if (has) out.push({ t: cur, q: quoted });
	return out;
}

/** 词分成选项和操作数：选项自己带值的（-e 模式、--include 模式）把值吃掉，不当路径。 */
function splitArgs(tokens, valueOpts) {
	const opts = [];
	const operands = [];
	let skip = false;
	for (const tk of tokens) {
		if (skip) { skip = false; continue; }
		const low = tk.t.toLowerCase();
		if (tk.t.startsWith("-") && tk.t !== "-") {
			opts.push(tk);
			const base = low.split("=")[0];
			if (!tk.t.includes("=") && valueOpts.indexOf(base) >= 0) skip = true;
			continue;
		}
		operands.push(tk);
	}
	return { opts, operands };
}

/** 路径里的 . 和 .. 算出来，前面的盘符 / 根目录保留。 */
function resolveDots(p) {
	const drive = /^[a-z]:\//.test(p) ? p.slice(0, 3) : "";
	const rest = drive ? p.slice(3) : p;
	const absolute = rest.startsWith("/");
	const parts = [];
	for (const seg of rest.split("/")) {
		if (!seg || seg === ".") continue;
		if (seg === "..") {
			if (parts.length && parts[parts.length - 1] !== "..") parts.pop();
			else if (!absolute) parts.push("..");
			continue;
		}
		parts.push(seg);
	}
	return (drive || (absolute ? "/" : "")) + parts.join("/");
}

/** 路径归一：去掉引号、反斜杠换 /、~ 和 $HOME 换成用户目录、/c/xxx 当 c:/xxx、相对路径接在 base 后面。 */
function normPath(raw, base, home) {
	let s = String(raw == null ? "" : raw).trim();
	if (!s) return "";
	s = s.replace(/^["']|["']$/g, "");
	const wild = s.search(/[*?]/);
	if (wild >= 0) s = s.slice(0, wild);
	s = s.replace(/\\/g, "/");
	s = s.replace(/\$HOME/gi, home || "~");
	s = s.replace(/\$env:USERPROFILE/gi, home || "~");
	if (s === "~") s = home || "~";
	else if (s.startsWith("~/")) s = (home || "") + "/" + s.slice(2);
	s = s.replace(/^\/[a-zA-Z]\//, (m) => m[1] + ":" + m.slice(2));
	s = s.toLowerCase();
	if (!/^[a-z]:\//.test(s) && !s.startsWith("/")) {
		s = (base || "") + "/" + s;
	}
	return resolveDots(s);
}

/** 这个路径在允许的目录里吗（自己在里面、或里面的子目录）。 */
function inside(path, roots) {
	const p = String(path || "").toLowerCase();
	if (!p) return false;
	for (const root of roots) {
		if (!root) continue;
		if (p === root) return true;
		if (p.startsWith(root.endsWith("/") ? root : root + "/")) return true;
	}
	return false;
}

function normalizeRules(rules) {
	const r = rules || {};
	const cwd = normPath(r.cwd || "", "", "");
	const home = normPath(r.home || "", cwd, "");
	const roots = [];
	for (const x of r.roots || []) {
		const n = normPath(x, cwd, home);
		if (n && roots.indexOf(n) < 0) roots.push(n);
	}
	if (cwd && roots.indexOf(cwd) < 0) roots.unshift(cwd);
	const allow = (r.allow || []).map((x) => String(x).toLowerCase());
	return { cwd, home, roots, allow, texts: r.texts || {} };
}

/** 命令名：去掉路径和 .exe 后缀。 */
function cmdName(t) {
	let s = String(t || "").replace(/\\/g, "/");
	s = s.slice(s.lastIndexOf("/") + 1);
	s = s.replace(/\.(exe|cmd|bat)$/i, "");
	return s.toLowerCase();
}

/** 第一个不带引号的、不是选项也不是选项值的词 = 子命令。 */
function subcommand(tokens, valueOpts) {
	const { operands } = splitArgs(tokens, valueOpts);
	return operands.length ? operands[0].t.toLowerCase() : "";
}

/** git 的子命令（跳过 -C 之类全局选项）。 */
function gitSub(tokens) {
	const rest = tokens.slice(1);
	const { operands } = splitArgs(rest, GIT_VALUE_OPTS);
	if (!operands.length) return { cmd: "", rest: [] };
	const idx = rest.indexOf(operands[0]);
	return { cmd: operands[0].t.toLowerCase(), rest: rest.slice(idx + 1) };
}

const GIT_CONFIG_READ_OPTS = ["--get", "--get-all", "--get-regexp", "--list", "-l"];
const GIT_CONFIG_WRITE_OPTS = ["--unset", "--unset-all", "--add", "--replace-all", "--rename-section",
	"--remove-section", "--edit", "-e"];

/** git config 是读还是写：一个操作数（git config user.name）是读，两个及以上才是写；--global 不算。 */
function gitConfigIsWrite(rest) {
	const { opts, operands } = splitArgs(rest, []);
	for (const o of opts) {
		const low = o.t.toLowerCase().split("=")[0];
		if (GIT_CONFIG_WRITE_OPTS.indexOf(low) >= 0) return true;
	}
	for (const o of opts) {
		const low = o.t.toLowerCase().split("=")[0];
		if (GIT_CONFIG_READ_OPTS.indexOf(low) >= 0) return false;
	}
	return operands.length > 1;
}

/** PowerShell 的参数：-ExecutionPolicy Bypass、-EncodedCommand（缩写也算）。 */
function powershellBlocked(tokens) {
	for (let i = 0; i < tokens.length; i++) {
		const raw = tokens[i].t;
		if (!raw.startsWith("-")) continue;
		const body = raw.split(":")[0].replace(/^-+/, "").toLowerCase();
		if (!body) continue;
		if ("encodedcommand".indexOf(body) === 0 || body === "ec") return true;
		if ("executionpolicy".indexOf(body) === 0) {
			const inline = raw.includes(":") ? raw.split(":").slice(1).join(":") : "";
			const value = (inline || (tokens[i + 1] ? tokens[i + 1].t : "")).toLowerCase();
			if (value === "bypass") return true;
		}
	}
	return false;
}

/** 这个工具递归吗？ */
function isRecursive(name, tokens) {
	const { opts } = splitArgs(tokens, []);
	if (name === "grep") {
		for (const o of opts) {
			const low = o.t.toLowerCase();
			if (low === "--recursive" || low === "--dereference-recursive") return true;
			if (/^-[^-]/.test(low) && /[rR]/.test(low.slice(1))) return true;
		}
		return false;
	}
	if (name === "rg" || name === "ripgrep" || name === "find") return true;
	if (name === "dir") return tokens.some((t) => /^\/[sS]$/.test(t.t));
	if (name === "ls") return tokens.some((t) => /^-[rR]$/.test(t.t));
	if (name === "get-childitem" || name === "gci") {
		return opts.some((o) => /^-rec(urse)?$/i.test(o.t) || /^-r$/i.test(o.t));
	}
	return false;
}

/** 搜索起点：命令里写的路径（没写就是当前目录）。管道符后面的词不是路径。 */
function searchPaths(name, tokens) {
	const pipe = tokens.findIndex((t) => t.t === "|" || t.t === "||");
	const rest = tokens.slice(1, pipe >= 0 ? pipe : tokens.length);
	if (name === "grep") {
		const { opts, operands } = splitArgs(rest, GREP_VALUE_OPTS);
		const hasE = opts.some((o) => ["-e", "--regexp"].indexOf(o.t.toLowerCase()) >= 0);
		return (hasE ? operands : operands.slice(1)).map((o) => o.t);
	}
	if (name === "rg" || name === "ripgrep") {
		const { opts, operands } = splitArgs(rest, RG_VALUE_OPTS);
		// --files 只列文件、不带搜索词，第一个操作数就是路径
		const filesOnly = opts.some((o) => ["--files", "--files-without-match"].indexOf(o.t.toLowerCase()) >= 0);
		if (filesOnly) return operands.map((o) => o.t);
		const hasE = opts.some((o) => ["-e", "--regexp"].indexOf(o.t.toLowerCase()) >= 0);
		return (hasE ? operands : operands.slice(1)).map((o) => o.t);
	}
	if (name === "find") {
		const out = [];
		for (const tk of rest) {
			if (tk.t.startsWith("-") || tk.t.startsWith("(") || tk.t.startsWith("!")) break;
			out.push(tk.t);
		}
		return out;
	}
	if (name === "dir") {
		return rest.filter((t) => !t.t.startsWith("/") && !t.t.startsWith("-")).map((t) => t.t);
	}
	if (name === "ls") {
		return splitArgs(rest, []).operands.map((o) => o.t);
	}
	if (name === "get-childitem" || name === "gci") {
		return splitArgs(rest, GCI_VALUE_OPTS).operands.map((o) => o.t);
	}
	return [];
}

function reasonFor(kind, path, rules) {
	const texts = rules.texts || {};
	let text = texts[kind];
	if (typeof text !== "string" || !text) text = "boxbox blocked this command (" + kind + ")";
	text = text.split("{path}").join(path || "");
	const fix = texts[kind + ".fix"] || texts.fix;
	if (typeof fix === "string" && fix) text = text + "\n" + fix.split("{path}").join(path || "");
	return text;
}

/**
 * 判断一条命令要不要拦。放行返回 null，拦下返回 { kind, reason }。
 * kind：search（工作目录外的大范围搜索）/ powershell / push / pr / gitconfig。
 */
export function judge(command, rules) {
	const r = normalizeRules(rules);
	return judgeText(String(command == null ? "" : command), r, 0, r.cwd);
}

function judgeText(text, r, depth, base0) {
	if (!text.trim()) return null;
	if (!r.cwd && !r.roots.length) return null;   // 没有规则（BOXBOX_GUARD 没给）：一律放行
	let base = base0;
	for (const seg of splitSegments(text)) {
		const tokens = tokenize(seg);
		if (!tokens.length) continue;
		const name = cmdName(tokens[0].t);
		if (name === "cd" || name === "chdir" || name === "pushd") {
			const rest = tokens.slice(1).filter((t) => !t.t.startsWith("-"));
			base = rest.length ? normPath(rest[0].t, base, r.home) : r.home;
			continue;
		}
		const hit = judgeSegment(name, tokens, base, r);
		if (hit) return hit;
		if (depth < MAX_UNWRAP) {
			const inner = unwrap(seg);
			if (inner) {
				const sub = judgeText(inner, r, depth + 1, base);
				if (sub) return sub;
			}
		}
	}
	return null;
}

function judgeSegment(name, tokens, base, r) {
	if (name === "powershell" || name === "pwsh") {
		if (powershellBlocked(tokens)) return { kind: "powershell", reason: reasonFor("powershell", "", r) };
	}
	if (name === "git") {
		const sub = gitSub(tokens);
		if (sub.cmd === "push" && r.allow.indexOf("push") < 0) {
			return { kind: "push", reason: reasonFor("push", "", r) };
		}
		if (sub.cmd === "config" && gitConfigIsWrite(sub.rest)) {
			return { kind: "gitconfig", reason: reasonFor("gitconfig", "", r) };
		}
	}
	if (name === "gh") {
		const { operands } = splitArgs(tokens.slice(1), GH_VALUE_OPTS);
		const words = operands.map((o) => o.t.toLowerCase());
		if (words[0] === "pr" && words[1] === "create" && r.allow.indexOf("pr") < 0) {
			return { kind: "pr", reason: reasonFor("pr", "", r) };
		}
	}
	if (r.roots.length && isRecursive(name, tokens)) {
		const paths = searchPaths(name, tokens);
		const starts = paths.length ? paths : [null];
		for (const p of starts) {
			const abs = p === null ? base : normPath(p, base, r.home);
			if (!abs) continue;   // 只有通配符，判不出来，放行
			if (!inside(abs, r.roots)) return { kind: "search", reason: reasonFor("search", p || abs, r) };
		}
	}
	return null;
}

/** 命令归一：去掉开头的 cd <目录> && 和多余空白，比对叫停过的命令时用。 */
function normCommand(s) {
	let t = String(s == null ? "" : s).trim();
	const m = /^cd\s+("[^"]*"|'[^']*'|\S+)\s*&&\s*/.exec(t);
	if (m) t = t.slice(m[0].length);
	return t.replace(/\s+/g, " ").trim();
}

/** 这条命令刚被编程助手叫停过吗（BOXBOX_GUARD_STOPPED 文件里记着）。 */
function stoppedCommand(command) {
	const path = process.env[STOPPED_ENV];
	if (!path) return false;
	let content;
	try {
		content = fs.readFileSync(path, "utf8");
	} catch (e) {
		return false;   // 文件不在或读不到：当作没有叫停过
	}
	const cmd = normCommand(command);
	if (!cmd) return false;
	for (const line of content.split(/\r?\n/)) {
		const one = normCommand(line);
		if (one && one === cmd) return true;
	}
	return false;
}

function loadRules() {
	const raw = process.env[RULE_ENV];
	if (!raw) return {};
	try {
		return JSON.parse(raw) || {};
	} catch (e) {
		return {};
	}
}

function logBlock(kind, command) {
	const path = process.env[LOG_ENV];
	if (!path) return;
	try {
		fs.appendFileSync(path, JSON.stringify({ at: new Date().toISOString(), kind, command }) + "\n", "utf8");
	} catch (e) {
		// 写不进去也不影响拦
	}
}

export default function (pi) {
	pi.on("tool_call", (event) => {
		if (!event || event.toolName !== "bash") return undefined;
		const command = String((event.input && event.input.command) || "");
		const rules = loadRules();
		if (stoppedCommand(command)) {
			const texts = normalizeRules(rules).texts || {};
			const reason = (typeof texts.stopped === "string" && texts.stopped) ? texts.stopped : STOPPED_TEXT;
			logBlock("stopped", command);
			return { block: true, reason };
		}
		const hit = judge(command, rules);
		if (!hit) return undefined;
		logBlock(hit.kind, command);
		return { block: true, reason: hit.reason };
	});
}
