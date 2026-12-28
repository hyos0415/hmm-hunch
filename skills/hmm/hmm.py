#!/usr/bin/env python3
"""/hmm 기록장. 기록·모아 보기·결정 화면은 로컬 파일만 쓴다. vs는 적은 말을 두 도구에 보낸다."""
import argparse
import collections
import datetime as dt
import glob
import json
import os
import re
import sys

import check
import report
import vs

HOME = os.path.expanduser("~")
FILE = os.environ.get("HMM_FILE") or HOME + "/.hmm/log.jsonl"
AGY = os.environ.get("HMM_AGY_LOGS") or HOME + "/.gemini/antigravity-cli/brain/*/.system_generated/logs/transcript.jsonl"
CLAUDE = os.environ.get("HMM_CLAUDE_LOGS") or HOME + "/.claude/projects/*/*.jsonl"
NAMES = {"claude": "Claude Code", "agy": "Antigravity", "codex": "Codex"}
NOT_TYPED = re.compile(r"^\s*(?:<command-|<local-command|<task-notification|<agent-message|\[Request interrupted"
                       r"|\[Orca:|Please carry out this task from my Orca coordinator|You did not call any tools\.)")
USER_TAG = re.compile(r"^\s*<USER_REQUEST>\s*|\s*</USER_REQUEST>\s*$")


def flat(text):
    return re.sub(r"\s+", " ", text or "").strip()


def cut(text, limit):
    text = flat(text)
    return text if len(text) <= limit else text[:limit * 2 // 3] + " … " + text[-(limit // 3):]


def text_of(content):
    if isinstance(content, str):
        return content
    return "\n".join(x.get("text") or "" for x in content or [] if isinstance(x, dict) and x.get("type") == "text")


def classify_tool(name):
    low = (name or "").lower()
    if any(k in low for k in ("search", "web", "fetch", "docs", "url", "get_doc")):
        return "search"
    if any(k in low for k in ("read", "glob", "grep", "find", "list_dir", "view_file")):
        return "read"
    return "other"


def count_tools(agent, path):
    """세션 로그에서 실제로 호출한 도구 횟수를 분류해 센다."""
    counts = {"search": 0, "read": 0, "other": 0}
    if not path or not os.path.isfile(path):
        return counts
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            for line in handle:
                if agent == "claude" and '"tool_use"' not in line:
                    continue
                if agent == "agy" and '"tool_calls"' not in line:
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if agent == "claude":
                    content = (row.get("message") or {}).get("content") if isinstance(row.get("message"), dict) else None
                    for b in content if isinstance(content, list) else ():
                        if isinstance(b, dict) and b.get("type") == "tool_use":
                            counts[classify_tool(b.get("name"))] += 1
                elif agent == "agy" and row.get("type") == "PLANNER_RESPONSE":
                    for tc in row.get("tool_calls") or ():
                        if isinstance(tc, dict):
                            counts[classify_tool(tc.get("name"))] += 1
    except OSError:
        pass
    return counts


def last_model(path):
    model = None
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            for line in handle:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                message = row.get("message")
                found = row.get("model") or (message.get("model") if isinstance(message, dict) else None)
                if found and found != "<synthetic>":
                    model = found
    except OSError:
        pass
    return model


def snapshot(agent, path):
    """원본 로그가 지워져도 무슨 일이었는지 알 수 있게 직전 내 말과 AI 답을 뽑는다."""
    if not path or not os.path.isfile(path):
        return "", ""
    last_u, last_a = "", ""
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            for line in handle:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if agent == "claude":
                    if row.get("isSidechain") or row.get("isMeta") or row.get("isCompactSummary"):
                        continue
                    msg = row.get("message") if isinstance(row.get("message"), dict) else {}
                    if row.get("type") == "assistant" and msg.get("model") != "<synthetic>":
                        txt = flat(text_of(msg.get("content")))
                        if txt:
                            last_a = txt
                    elif row.get("type") == "user":
                        origin = row.get("origin")
                        txt = flat(text_of(msg.get("content")))
                        if (isinstance(origin, dict) and origin.get("kind") == "human" and txt
                                and not NOT_TYPED.match(txt) and not txt.startswith("/hmm")):
                            last_u = txt
                elif agent == "agy":
                    if row.get("type") == "USER_INPUT" and row.get("source") == "USER_EXPLICIT":
                        txt = flat(USER_TAG.sub("", str(row.get("content") or "")))
                        if txt and not txt.startswith("/hmm"):
                            last_u = txt
                    elif row.get("type") == "PLANNER_RESPONSE":
                        txt = flat(str(row.get("content") or ""))
                        if txt:
                            last_a = txt
    except OSError:
        pass
    return cut(last_u, 300), cut(last_a, 400)


def find_claude_log(session):
    if not session:
        return None
    if os.environ.get("HMM_CLAUDE_LOGS"):
        matches = [p for p in glob.glob(CLAUDE) if os.path.basename(p) == f"{session}.jsonl"]
        return matches[0] if matches else None
    paths = glob.glob(f"{HOME}/.claude/projects/*/{glob.escape(session)}.jsonl")
    return paths[0] if paths else None


def find_agy_log(session):
    if not session:
        return None
    if os.environ.get("HMM_AGY_LOGS"):
        matches = [p for p in glob.glob(AGY) if f"/{session}/" in p or os.path.basename(os.path.dirname(p)) == session]
        return matches[0] if matches else None
    paths = glob.glob(f"{HOME}/.gemini/antigravity-cli/brain/{glob.escape(session)}/.system_generated/logs/transcript.jsonl")
    return paths[0] if paths else None


def locate(session):
    if session:  # Claude Code만 세션 ID를 채워 준다
        path = find_claude_log(session)
        return "claude", session, last_model(path) if path else None, path
    paths = glob.glob(AGY)  # Antigravity: 방금 쓰인 로그를 현재 세션으로 본다
    if not paths:
        return "agy", None, None, None
    path = max(paths, key=os.path.getmtime)
    sid = path.split("/brain/")[1].split("/")[0] if "/brain/" in path else os.path.basename(os.path.dirname(path))
    return "agy", sid, last_model(path), path


def add(session):
    note = " ".join(sys.stdin.read().split())
    agent, sid, model, path = locate(session)
    last_u, last_a = snapshot(agent, path)
    row = {"time": dt.datetime.now().astimezone().isoformat(timespec="seconds"), "agent": agent,
           "model": model, "session": sid, "cwd": os.getcwd(), "note": note,
           "last_user": last_u, "last_assistant": last_a}
    os.makedirs(os.path.dirname(FILE), mode=0o700, exist_ok=True)
    with open(os.open(FILE, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600), "a", encoding="utf-8") as out:
        out.write(json.dumps(row, ensure_ascii=False) + "\n")
    snap = " · 직전 대화 저장" if (last_u or last_a) else ""
    print(f"흠, 적어 뒀어. ({NAMES[agent]} · {model or '모델 모름'}{snap})")


def show():
    if not os.path.exists(FILE):
        print("아직 적은 게 없어.")
        return
    with open(FILE, encoding="utf-8") as handle:
        rows = [json.loads(line) for line in handle if line.strip()]
    since = dt.datetime.now().astimezone() - dt.timedelta(days=14)
    recent = collections.Counter((r["agent"], r.get("model")) for r in rows if dt.datetime.fromisoformat(r["time"]) >= since)
    print("최근 14일")
    for (agent, model), n in recent.most_common():
        print(f"- {NAMES.get(agent, agent)} · {model or '모델 모름'}: {n}번")
    if not recent:
        print("- 없음")
    print("\n마지막 20개")
    for r in rows[-20:]:
        print(f"- {r['time'][5:16].replace('T', ' ')} {NAMES.get(r['agent'], r['agent'])} · {r.get('model') or '모델 모름'} | {r.get('note') or '(말없이 흠)'}")
        if r.get("last_user"):
            print(f"  직전 내 말: {cut(r['last_user'], 90)}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("add").add_argument("--session", default="")
    sub.add_parser("list")
    comp = sub.add_parser("vs", help="같은 말을 두 도구에 시켜 블라인드 비교한다")
    comp.add_argument("--tools", default="claude,agy", help="비교할 두 도구 (claude, agy, codex 중 2개. 기본: claude,agy)")
    chosen = sub.add_parser("pick", help="vs에서 고른 쪽을 저장하고 정답을 알려 준다")
    chosen.add_argument("number")
    chosen.add_argument("--pick", required=True, choices=("A", "B", "none"))
    chosen.add_argument("--usable", required=True, choices=("A", "B", "AB", "none"), help="그대로 쓸 수 있는 쪽")
    chosen.add_argument("--kind", required=True, choices=vs.KINDS)
    facts = sub.add_parser("check", help="고른 뒤에 두 답의 사실을 확인한다")
    facts.add_argument("number")
    facts.add_argument("--yes", action="store_true", help="주장이 많아도 묻지 않고 확인한다")
    last = sub.add_parser("final", help="사실 확인을 본 뒤의 선택을 저장한다")
    last.add_argument("number")
    last.add_argument("--pick", required=True, choices=("A", "B", "none"))
    rep = sub.add_parser("report", help="기록·기계적 이상·비교 전적을 한 화면으로 모아 본다")
    rep.add_argument("--days", type=int, default=14, help="최근 며칠을 집계할지 (기본: 14)")
    rep.add_argument("--no-open", action="store_true", help="HTML 페이지를 브라우저로 열지 않는다")
    args = parser.parse_args()
    base = os.path.dirname(FILE)
    if args.cmd == "add":
        add(args.session)
    elif args.cmd == "list":
        show()
    elif args.cmd == "vs":
        return vs.compare(base, args.tools)
    elif args.cmd == "pick":
        return vs.pick(base, args.number, args.pick, args.usable, args.kind)
    elif args.cmd == "check":
        return check.check(base, args.number, args.yes)
    elif args.cmd == "final":
        return vs.final(base, args.number, args.pick)
    elif args.cmd == "report":
        return report.show(base, days=args.days, open_html=not args.no_open)


if __name__ == "__main__":
    sys.exit(main())
