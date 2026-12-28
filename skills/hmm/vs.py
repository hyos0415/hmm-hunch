"""/hmm vs: 같은 말을 두 도구에 시키고, 이름을 가려 나란히 보여 준다. 고른 뒤에 정답과 도구 사용 기록을 알려 준다."""
import concurrent.futures
import datetime as dt
import html
import json
import os
import random
import re
import shutil
import subprocess
import sys
import time

HOME = os.path.expanduser("~")
KINDS = ("방향 정하기", "글쓰기", "알아보기", "만들기")
TIMEOUT = 540
WRITABLE = ("/.claude", "/.gemini", "/.codex", "/.cache", "/Library")  # 도구들이 자기 기록을 남기는 곳
KEEP = 3600                                                           # 한쪽만 실패했을 때 성공한 답을 남겨 두는 시간(초)
# Antigravity는 MCP를 쓸 때마다 묻는데, 창 없이 돌면 물을 수 없어 거절하고 끝난다. 읽기만 하는 도구를 이번 실행에만 허락한다.
AGY_ALLOW = ["mcp(gemini-api_gemini-api-docs/gemini_search_docs)", "mcp(gemini-api_gemini-api-docs/gemini_get_doc)"]
CLOUD = ("/Library/Mobile Documents", "/Library/CloudStorage")        # 그 안에 있지만 내 문서인 곳
ALIASES = {"claude": "Claude Code", "agy": "Antigravity", "codex": "Codex"}


def sandbox(cwd):
    """맥의 잠금. Antigravity는 자기 --sandbox로도 파일을 고치므로 밖에서 막는다. 뒤에 쓴 규칙이 이긴다."""
    def sub(path):
        return "(subpath %s)" % json.dumps(path, ensure_ascii=False)
    rules = ["(version 1)(allow default)", "(deny file-write* %s)" % sub(HOME),
             "(allow file-write* %s (regex #\"^%s/\\.claude\\.json\"))" % (" ".join(sub(HOME + x) for x in WRITABLE), re.escape(HOME)),
             "(deny file-write* %s)" % " ".join(sub(HOME + x) for x in CLOUD)]
    if not (HOME + "/").startswith(cwd.rstrip("/") + "/"):
        rules.append("(deny file-write* %s)" % sub(cwd))
    return "".join(rules)


def run(command, request, cwd, limit):
    env = {k: v for k, v in os.environ.items()
           if k not in ("CLAUDECODE", "CLAUDE_EFFORT", "CLAUDE_PID", "ORCA_PANE_KEY", "ORCA_AGENT_PANE") and not k.startswith("CLAUDE_CODE_")}
    done = subprocess.run(["sandbox-exec", "-p", sandbox(cwd)] + command, input=request, cwd=cwd, env=env,
                          capture_output=True, text=True, timeout=limit)
    try:
        reply = json.loads(done.stdout)
    except ValueError:
        reply = {}
    return done, reply


def ask_claude(request, cwd, limit, extra):
    from hmm import count_tools, find_claude_log
    done, reply = run(["claude", "-p", "--output-format", "json", "--permission-mode", "manual",
                       "--allowedTools", "Read", "Glob", "Grep", "WebSearch", "WebFetch"] + extra, request, cwd, limit)
    if reply.get("is_error"):  # 한도에 걸리면 이유가 result에 온다
        done.stderr = str(reply.get("result") or done.stderr)
    used = reply.get("modelUsage") or {}
    model = max(used, key=lambda m: used[m].get("costUSD") or 0) if used else None
    sid = reply.get("session_id")
    tools = count_tools("claude", find_claude_log(sid)) if sid else {"search": 0, "read": 0, "other": 0}
    return done, "" if reply.get("is_error") else reply.get("result"), model, sid, tools


def ask_agy(request, cwd, limit, extra):
    from hmm import count_tools, find_agy_log, last_model
    done, reply = run(["agy", "--print=" + request, "--output-format", "json",
                       "--settings", json.dumps({"permissions": {"allow": AGY_ALLOW}})] + extra, "", cwd, limit)
    sid = reply.get("conversation_id")
    log = find_agy_log(sid) if sid else None
    tools = count_tools("agy", log) if log else {"search": 0, "read": 0, "other": 0}
    return done, reply.get("response") if reply.get("status") == "SUCCESS" else "", last_model(log) if log else None, sid, tools


def codex_config_model():
    try:
        with open(HOME + "/.codex/config.toml", encoding="utf-8", errors="replace") as handle:
            for line in handle:
                m = re.match(r'^\s*model\s*=\s*"([^"]+)"', line)
                if m:
                    return m.group(1)
    except OSError:
        pass
    return None


def ask_codex(request, cwd, limit, extra):
    from hmm import classify_tool
    chosen = os.environ.get("HMM_CODEX_MODEL", "").strip()
    cmd = ["codex", "exec", "--sandbox", "read-only", "--ephemeral", "--skip-git-repo-check",
           "--json", "-c", 'approval_policy="never"']
    if chosen:
        cmd += ["-m", chosen]
    done, _ = run(cmd + extra + ["-"], request, cwd, limit)
    sid, texts, errors = None, [], []
    tools = {"search": 0, "read": 0, "other": 0}
    for line in (done.stdout or "").splitlines():
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        kind = ev.get("type")
        if kind == "thread.started":
            sid = ev.get("thread_id") or sid
        elif kind == "item.completed":
            item = ev.get("item") if isinstance(ev.get("item"), dict) else {}
            itype = item.get("type")
            if itype == "agent_message" and item.get("text"):
                texts.append(str(item["text"]))
            elif itype == "web_search":
                tools["search"] += 1
            elif itype == "mcp_tool_call":
                tools[classify_tool(item.get("tool") or item.get("name"))] += 1
            elif itype in ("command_execution", "file_read"):
                tools["read" if itype == "file_read" else "other"] += 1
        elif kind == "error" and ev.get("message"):
            errors.append(str(ev["message"]))
        elif kind == "turn.failed" and isinstance(ev.get("error"), dict) and ev["error"].get("message"):
            errors.append(str(ev["error"]["message"]))
    if errors and not texts:
        msg = errors[-1]
        if "not supported when using Codex with a ChatGPT account" in msg:
            msg += " (HMM_CODEX_MODEL=gpt-6-luna 를 지정하거나 ~/.codex/config.toml 모델을 바꿔 줘)"
        done.stderr = msg
    model = chosen or codex_config_model()
    return done, "\n\n".join(texts), model, sid, tools


TOOLS = {"Claude Code": ask_claude, "Antigravity": ask_agy, "Codex": ask_codex}


def parse_tools(spec):
    raw = [x.strip().lower() for x in (spec or "claude,agy").split(",") if x.strip()]
    names = [ALIASES.get(x) for x in raw]
    if len(names) != 2 or any(n is None for n in names) or names[0] == names[1]:
        raise ValueError("도구는 claude, agy, codex 중에서 서로 다른 2개를 골라 줘. 예: --tools claude,agy")
    return names


def ask(name, request, cwd, limit=TIMEOUT, extra=()):
    """막힌 도구는 정상 종료하면서 빈 답을 내기도 한다. 빈 답은 실패로 본다."""
    started = time.monotonic()
    try:
        done, text, model, sid, tools = TOOLS[name](request, cwd, limit, list(extra))
    except subprocess.TimeoutExpired:
        return {"tool": name, "error": f"{limit // 60}분 안에 끝나지 않음"}
    except OSError as exc:
        return {"tool": name, "error": str(exc)}
    elapsed = round(time.monotonic() - started, 1)
    if done.returncode or not (text or "").strip():
        why = " ".join((done.stderr or done.stdout or "빈 답").split())[:300]
        return {"tool": name, "error": f"사용량 한도에 걸림. {why}" if re.search(r"hit your .*limit", why) else why}
    return {"tool": name, "model": model, "session": sid, "elapsed_sec": elapsed, "tool_uses": tools, "text": text.strip()}


def format_meta(info):
    parts = []
    if info.get("elapsed_sec") is not None:
        parts.append(f"{info['elapsed_sec']}초")
    tu = info.get("tool_uses")
    if isinstance(tu, dict):
        parts.append(f"검색 {tu.get('search', 0)}, 읽기 {tu.get('read', 0)}, 기타 {tu.get('other', 0)}")
    return f" ({' · '.join(parts)})" if parts else ""


# ---- 보여 주기: 두 답에 같은 서식을 적용한다 ----

def inline(text, single):
    kept = []

    def keep(match):
        kept.append("<code>" + html.escape(match[1], quote=False) + "</code>")
        return f"\0{len(kept) - 1}\0"
    text = html.escape(re.sub(r"`([^`]+)`", keep, text.replace("\0", "")), quote=False)
    text = re.sub(r"\[([^\]]+)\]\([^)\s]+\)", r"<u>\1</u>", text)
    text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text)
    text = re.sub(r"(?<![*\w])\*(?=\S)([^*]+?)(?<=\S)\*(?![*\w])", rf"<{single}>\1</{single}>", text)
    return re.sub("\0(\\d+)\0", lambda m: kept[int(m[1])], text)


def cells(line):
    return [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", line.strip().strip("|"))]


def render(text, single=None):
    # 별표 하나: 별표 두 개도 쓰는 답이면 마크다운(기울임), 아니면 슬랙 문법(굵게)
    single = single or ("i" if "**" in text else "b")
    out, lines, i = [], text.split("\n"), 0
    while i < len(lines):
        line = lines[i]
        fence = re.match(r"\s*(`{3,}|~{3,})", line)
        if fence:
            end = next((j for j in range(i + 1, len(lines)) if lines[j].strip().startswith(fence[1])), len(lines))
            out.append("<pre>" + html.escape("\n".join(lines[i + 1:end]), quote=False) + "</pre>")
            i = end + 1
        elif line.startswith(">"):
            end = next((j for j in range(i, len(lines)) if not lines[j].startswith(">")), len(lines))
            out.append("<blockquote>" + render("\n".join(re.sub(r"^> ?", "", x) for x in lines[i:end]), single) + "</blockquote>")
            i = end
        elif "|" in line and i + 1 < len(lines) and re.fullmatch(r"\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*", lines[i + 1]) and "|" in lines[i + 1]:
            end = next((j for j in range(i + 2, len(lines)) if "|" not in lines[j]), len(lines))
            rows = ["".join(f"<{tag}>{inline(c, single)}</{tag}>" for c in cells(x))
                    for tag, x in [("th", line)] + [("td", x) for x in lines[i + 2:end]]]
            out.append("<div class=wide><table>" + "".join(f"<tr>{r}</tr>" for r in rows) + "</table></div>")
            i = end
        else:
            head, item = re.match(r"(#{1,6})\s+(.*)", line), re.match(r"(\s*)(\d+[.)]|[-*+•])\s+(.*)", line)
            if head:
                out.append(f"<h3>{inline(head[2], single)}</h3>")
            elif re.fullmatch(r"\s*([-*_])(\s*\1){2,}\s*", line):
                out.append("<hr>")
            elif item:
                mark = item[2] if item[2][0].isdigit() else "•"
                out.append(f'<p class=li style="margin-left:{min(len(item[1].expandtabs(4)), 12) * .5}em"><span>{mark}</span><span>{inline(item[3], single)}</span></p>')
            elif line.strip():
                out.append(f"<p>{inline(line.strip(), single)}</p>")
            i += 1
    return "".join(out)


PAGE = """<!DOCTYPE html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>hmm vs</title><style>
:root{color-scheme:light dark;--bg:light-dark(#fff,#101418);--ink:light-dark(#101418,#eef0f2);--soft:light-dark(#eceef0,#262c33);--rule:light-dark(#aab0b6,#59616a)}
*{box-sizing:border-box;min-width:0}body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.65 system-ui,"Apple SD Gothic Neo",sans-serif;word-break:keep-all;overflow-wrap:anywhere}
header,main,footer{max-width:1240px;margin:auto;padding:24px max(4vw,16px)}h1{font-size:32px;line-height:1.2;margin:0 0 10px}header p{margin:0;white-space:pre-wrap}
main{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:clamp(20px,4vw,56px);padding-block:0}h2{margin:0 0 16px;padding:10px 14px;background:#ffd84a;color:#101418;font-size:26px;line-height:1.1}
h3{font-size:18px;margin:1.2em 0 .5em}p{margin:0 0 .7em}.li{display:flex;gap:.6em}.li span:first-child{flex:none}blockquote{margin:0 0 1em;padding-left:14px;border-left:3px solid var(--rule)}
code,pre{font-family:ui-monospace,monospace;font-size:.9em;background:var(--soft);border-radius:4px}code{padding:1px 5px}pre{padding:12px;overflow-x:auto;word-break:normal}
.wide{overflow-x:auto;margin-bottom:1em}table{border-collapse:collapse;font-size:15px}th,td{border:1px solid var(--rule);padding:6px 9px;text-align:left;vertical-align:top}
details{border-block:1px solid var(--rule)}summary{cursor:pointer;padding:10px 0}.raw{white-space:pre-wrap;font-size:14px;padding-bottom:16px}
@media(max-width:620px){main{grid-template-columns:minmax(0,1fr)}}</style></head><body>
<header><h1>어느 쪽을 쓰시겠어요?</h1><p>%s</p></header><main>%s</main>
<footer><h3>대화창에 답해 주세요</h3><p>1. A와 B는 각각 그대로 쓸 수 있나? 아니면 어디를 고쳐야 하나?</p><p>2. 하나만 쓴다면 어느 쪽이고, 왜인가?</p></footer></body></html>"""


def page(request, texts):
    side = '<section><h2>%s</h2>%s<details><summary>받은 원문 보기</summary><div class="raw">%s</div></details></section>'
    return PAGE % (html.escape(request), "".join(side % (n, render(t), html.escape(t)) for n, t in texts.items()))


# ---- 실행과 저장 ----

def write(path, text):
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as out:
        out.write(text)


def show(path):
    if not os.environ.get("HMM_NO_OPEN"):
        subprocess.run(["open", path], capture_output=True)


def picks(base):
    book = os.path.join(base, "vs.jsonl")
    if not os.path.exists(book):
        return []
    with open(book, encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def compare(base, tools_spec="claude,agy"):
    request, cwd = sys.stdin.read().strip("\n"), os.path.realpath(os.getcwd())
    if not request.strip():
        print("무엇을 시킬지 적어 줘. 예: /hmm vs 이 메일에 답장 써줘")
        return 1
    try:
        chosen = parse_tools(tools_spec)
    except ValueError as exc:
        print(str(exc))
        return 1
    if not shutil.which("sandbox-exec"):
        print("파일을 못 고치게 막는 기능(sandbox-exec)이 없어서 멈췄어. 지금은 맥에서만 돼.")
        return 1
    half, kept = os.path.join(base, "vs-half.json"), None
    if os.path.exists(half) and time.time() - os.path.getmtime(half) < KEEP:
        with open(half, encoding="utf-8") as handle:
            before = json.load(handle)
        if (before["request"], before["cwd"], before.get("tools", ["Claude Code", "Antigravity"])) == (request, cwd, chosen):
            kept = before["answer"]
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        answers = list(pool.map(lambda name: kept if kept and kept["tool"] == name else ask(name, request, cwd), chosen))
    failed = [x for x in answers if "error" in x]
    if failed:
        print("비교하지 못했어. 한쪽 답만으로는 보여 주지 않을게.")
        done = [x for x in answers if "error" not in x]
        if done:
            os.makedirs(base, mode=0o700, exist_ok=True)
            write(half, json.dumps({"request": request, "cwd": cwd, "tools": chosen, "answer": done[0]}, ensure_ascii=False))
            print("성공한 답은 남겨 뒀어. 1시간 안에 같은 말로 다시 하면 실패한 쪽만 돌려.")
        for x in failed:
            print(f"- {x['tool']}: {x['error']}")
        return 1
    if os.path.exists(half):
        os.remove(half)
    random.SystemRandom().shuffle(answers)
    sides = dict(zip("AB", answers))
    now = dt.datetime.now().astimezone()
    number = now.strftime("%m%d-%H%M%S")
    folder = os.path.join(base, "vs", number)
    os.makedirs(folder, mode=0o700)
    write(folder + "/answer.json", json.dumps({"time": now.isoformat(timespec="seconds"), "cwd": cwd, "request": request, **sides}, ensure_ascii=False))
    write(folder + "/index.html", page(request, {n: x["text"] for n, x in sides.items()}))
    show(folder + "/index.html")
    print(f"비교 {number}\n{folder}/index.html")
    return 0


def pick(base, number, choice, usable, kind):
    path = os.path.join(base, "vs", os.path.basename(number), "answer.json")
    book = os.path.join(base, "vs.jsonl")
    if not os.path.exists(path):
        print(f"비교 {number}을 찾지 못했어.")
        return 1
    if number in [r["id"] for r in picks(base)]:
        print(f"비교 {number}은 이미 저장했어.")
        return 1
    with open(path, encoding="utf-8") as handle:
        saved = json.load(handle)
    row = {"id": number, "kind": kind, "pick": choice, "usable": [] if usable == "none" else list(usable),
           "why": sys.stdin.read().strip(), **saved}
    with open(os.open(book, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600), "a", encoding="utf-8") as out:
        out.write(json.dumps(row, ensure_ascii=False) + "\n")
    print("저장했어." + ("" if choice == "none" else f" 고른 쪽은 {saved[choice]['tool']}."))
    for side in "AB":
        print(f"- {side}: {saved[side]['tool']} · {saved[side].get('model') or '모델 모름'}{format_meta(saved[side])}")
    return 0


def final(base, number, choice):
    """사실 확인을 본 뒤의 선택. 처음 고른 것은 지우지 않는다."""
    rows = picks(base)
    mine = [r for r in rows if r["id"] == number]
    if not mine:
        print(f"비교 {number}을 찾지 못했어.")
        return 1
    mine[0]["final"], mine[0]["final_why"] = choice, sys.stdin.read().strip()
    book = os.path.join(base, "vs.jsonl")
    write(book + ".new", "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    os.replace(book + ".new", book)
    print(f"저장했어. 처음 {mine[0]['pick']}, 사실 확인 뒤 {choice}.")
    return 0
