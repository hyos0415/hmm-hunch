"""/hmm report: 기록·로컬 로그 기계적 이상·비교 전적을 한 화면(터미널 + HTML)으로 모아 본다. AI 호출 0원."""
import collections
import datetime as dt
import glob
import html
import json
import os

import vs

MIN_SAMPLE = 3  # 일의 종류별 비교 판단을 내리기 위한 최소 표본 수


def load_notes(base, since):
    path = os.path.join(base, "log.jsonl")
    if not os.path.exists(path):
        return [], []
    all_rows = []
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                try:
                    all_rows.append(json.loads(line))
                except ValueError:
                    continue
    recent = [r for r in all_rows if _when(r.get("time")) and _when(r.get("time")) >= since]
    return recent, all_rows


def _when(value):
    if not value:
        return None
    try:
        t = dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return t if t.tzinfo else t.astimezone()
    except ValueError:
        return None


def scan_anomalies(since):
    """로컬 로그에서 기계적 이상(한도 도달·강제 중단·압축 반복·에러 다발·하위 세션 폭주)만 센다. 감정 추측 없음."""
    from hmm import AGY, CLAUDE
    cutoff = since.timestamp()
    findings = []

    # 1) Claude Code 로그
    burst = collections.Counter()
    for path in glob.glob(CLAUDE):
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            continue
        if mtime < cutoff:
            continue
        day = dt.datetime.fromtimestamp(mtime).astimezone().strftime("%m-%d")
        proj = os.path.basename(os.path.dirname(path))
        burst[(day, proj)] += 1
        turns = interrupts = task_stops = compacts = limits = errors = 0
        try:
            with open(path, encoding="utf-8", errors="replace") as handle:
                for line in handle:
                    if "hit your" in line and "limit" in line:
                        limits += 1
                    if not any(k in line for k in ('"human"', '"isCompactSummary"', '"is_error"', '"TaskStop"', "[Request interrupted")):
                        continue
                    try:
                        r = json.loads(line)
                    except ValueError:
                        continue
                    if r.get("isCompactSummary"):
                        compacts += 1
                    msg = r.get("message") if isinstance(r.get("message"), dict) else {}
                    content = msg.get("content")
                    if r.get("type") == "user" and not r.get("isMeta") and not r.get("isCompactSummary"):
                        raw = content if isinstance(content, str) else " ".join(
                            x.get("text", "") for x in (content or ()) if isinstance(x, dict) and x.get("type") == "text")
                        if "[Request interrupted" in raw:
                            interrupts += 1
                        o = r.get("origin")
                        if isinstance(o, dict) and o.get("kind") == "human" and raw.strip() and not raw.lstrip().startswith(("<command-", "<local-command", "<task-notification", "[Request interrupted")):
                            turns += 1
                    if isinstance(content, list):
                        for b in content:
                            if not isinstance(b, dict):
                                continue
                            if b.get("type") == "tool_result" and b.get("is_error"):
                                errors += 1
                            elif b.get("type") == "tool_use" and b.get("name") == "TaskStop":
                                task_stops += 1
        except OSError:
            continue
        reasons = []
        if limits:
            reasons.append(f"한도 도달 {limits}회")
        if task_stops:
            reasons.append(f"작업 중단(TaskStop) {task_stops}회")
        if interrupts >= 2:
            reasons.append(f"강제 중단 {interrupts}회")
        if compacts >= 2:
            reasons.append(f"압축 {compacts}회")
        if errors >= 5:
            reasons.append(f"도구 오류 {errors}회")
        if reasons and turns >= 1:
            findings.append({
                "mtime": mtime, "day": day, "tool": "Claude Code",
                "target": f"{proj[-24:]} ({os.path.basename(path)[:8]})",
                "summary": f"{turns}턴 · " + ", ".join(reasons),
            })

    for (day, proj), cnt in burst.items():
        if cnt >= 10:
            findings.append({
                "mtime": dt.datetime.now().timestamp(), "day": day, "tool": "Claude Code",
                "target": proj[-24:], "summary": f"같은 날 세션/하위 실행 {cnt}개 폭주",
            })

    # 2) Antigravity 로그
    for path in glob.glob(AGY):
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            continue
        if mtime < cutoff:
            continue
        turns = errors = 0
        try:
            with open(path, encoding="utf-8", errors="replace") as handle:
                for line in handle:
                    if not any(k in line for k in ("USER_EXPLICIT", '"ERROR"', '"exit_code"')):
                        continue
                    try:
                        r = json.loads(line)
                    except ValueError:
                        continue
                    if r.get("type") == "USER_INPUT" and r.get("source") == "USER_EXPLICIT":
                        turns += 1
                    if r.get("status") == "ERROR" or (isinstance(r.get("exit_code"), int) and r.get("exit_code") != 0):
                        errors += 1
        except OSError:
            continue
        if turns >= 2 and errors >= 5:
            sid = path.split("/brain/")[1].split("/")[0][:8] if "/brain/" in path else os.path.basename(os.path.dirname(path))[:8]
            day = dt.datetime.fromtimestamp(mtime).astimezone().strftime("%m-%d")
            findings.append({
                "mtime": mtime, "day": day, "tool": "Antigravity",
                "target": sid, "summary": f"{turns}턴 · 오류/실패 {errors}회",
            })

    findings.sort(key=lambda x: x["mtime"], reverse=True)
    return findings[:12]


def check_wrongs(base, number):
    """v2 check.json이 있을 때만 A/B별 확인된 틀림 수를 읽는다. 예전 v1 채점지는 쓰지 않는다."""
    path = os.path.join(base, "vs", os.path.basename(str(number)), "check.json")
    try:
        with open(path, encoding="utf-8") as handle:
            state = json.load(handle)
    except (OSError, ValueError):
        return None
    if not isinstance(state, dict) or state.get("v") != 2 or not isinstance(state.get("claims"), list):
        return None
    counts = {"A": 0, "B": 0}
    for c in state["claims"]:
        if c.get("side") in counts and c.get("result") == "틀림":
            counts[c["side"]] += 1
    return counts


def summarize_vs(base, rows):
    """일의 종류별로만 집계한다. 하나의 총점으로 합치지 않는다."""
    by_kind = {}
    for kind in vs.KINDS:
        mine = [r for r in rows if r.get("kind") == kind]
        if not mine:
            continue
        tools = collections.defaultdict(lambda: {"runs": 0, "usable": 0, "pick": 0, "final": 0, "flipped_away": 0, "wrongs": 0, "checked": 0})
        flips = 0
        for r in mine:
            wrongs = check_wrongs(base, r.get("id", ""))
            for side in ("A", "B"):
                if side not in r:
                    continue
                tname = r[side]["tool"]
                tools[tname]["runs"] += 1
                if side in (r.get("usable") or ()):
                    tools[tname]["usable"] += 1
                if r.get("pick") == side:
                    tools[tname]["pick"] += 1
                final_side = r.get("final") or r.get("pick")
                if final_side == side:
                    tools[tname]["final"] += 1
                if r.get("final") and r.get("final") != r.get("pick") and r.get("pick") == side:
                    tools[tname]["flipped_away"] += 1
                if wrongs is not None:
                    tools[tname]["checked"] += 1
                    tools[tname]["wrongs"] += wrongs[side]
            if r.get("final") and r.get("final") != r.get("pick"):
                flips += 1
        by_kind[kind] = {"count": len(mine), "enough": len(mine) >= MIN_SAMPLE, "flips": flips, "tools": dict(tools)}
    return by_kind


def render_html(days, recent_notes, all_notes, anomalies, vs_rows, by_kind):
    from hmm import NAMES, cut
    style = vs.PAGE.split("<style>")[1].split("</style>")[0]
    parts = []

    # 1. /hmm 메모
    note_counts = collections.Counter((NAMES.get(r["agent"], r["agent"]), r.get("model") or "모델 모름") for r in recent_notes)
    s1 = [f"<section class=card><h2>1. 최근 {days}일 /hmm 메모 ({len(recent_notes)}건)</h2>"]
    if note_counts:
        rows_html = "".join(f"<tr><td>{html.escape(a)}</td><td>{html.escape(m)}</td><td>{n}</td></tr>" for (a, m), n in note_counts.most_common())
        s1.append(f"<div class=wide><table><tr><th>도구</th><th>모델</th><th>횟수</th></tr>{rows_html}</table></div>")
    else:
        s1.append("<p>최근 기록이 없습니다.</p>")
    if all_notes:
        items = []
        for r in reversed(all_notes[-10:]):
            snap = f"<div class=sub>직전 내 말: {html.escape(cut(r['last_user'], 110))}</div>" if r.get("last_user") else ""
            items.append(
                f"<li><b>{html.escape(r['time'][5:16].replace('T', ' '))}</b> · {html.escape(NAMES.get(r['agent'], r['agent']))} "
                f"({html.escape(r.get('model') or '모델 모름')}): {html.escape(r.get('note') or '(말없이 흠)')}{snap}</li>")
        s1.append("<ul>" + "".join(items) + "</ul>")
    s1.append("</section>")
    parts.append("".join(s1))

    # 2. 기계적 이상
    s2 = [f"<section class=card><h2>2. 최근 {days}일 로컬 로그 기계적 이상 (비용 0원 실측)</h2>"]
    s2.append("<p class=sub>감정 추측 없이 한도 도달·중단·압축 반복·오류 다발·하위 실행 폭주만 표시합니다.</p>")
    if anomalies:
        rows_html = "".join(
            f"<tr><td>{html.escape(a['day'])}</td><td>{html.escape(a['tool'])}</td><td><code>{html.escape(a['target'])}</code></td><td>{html.escape(a['summary'])}</td></tr>"
            for a in anomalies)
        s2.append(f"<div class=wide><table><tr><th>날짜</th><th>도구</th><th>세션/폴더</th><th>기록된 이상</th></tr>{rows_html}</table></div>")
    else:
        s2.append("<p>뚜렷한 기계적 이상이 발견되지 않았습니다.</p>")
    s2.append("</section>")
    parts.append("".join(s2))

    # 3. /hmm vs 전적
    s3 = [f"<section class=card><h2>3. /hmm vs 일의 종류별 전적 (총 {len(vs_rows)}건)</h2>"]
    if not by_kind:
        s3.append("<p>아직 저장된 비교가 없습니다. <code>/hmm vs 시킬 말</code>로 시작하세요.</p>")
    else:
        for kind, info in by_kind.items():
            badge = "" if info["enough"] else f' <span class=warn>표본 부족 ({info["count"]}/{MIN_SAMPLE}건)</span>'
            s3.append(f"<h3>{html.escape(kind)} · {info['count']}건{badge}</h3>")
            rows_html = "".join(
                f"<tr><td>{html.escape(tool)}</td><td>{st['runs']}</td><td>{st['usable']}</td><td>{st['pick']}</td><td>{st['final']}</td><td>{st['flipped_away']}</td><td>{st['wrongs'] if st['checked'] else '-'}</td></tr>"
                for tool, st in sorted(info["tools"].items()))
            s3.append("<div class=wide><table><tr><th>도구</th><th>참여</th><th>그대로 사용</th><th>처음 선택</th><th>최종 선택</th><th>확인 뒤 번복됨</th><th>확인된 틀림</th></tr>"
                      + rows_html + "</table></div>")
        recent_vs = []
        for r in reversed(vs_rows[-10:]):
            p_tool = r[r["pick"]]["tool"] if r.get("pick") in ("A", "B") else "없음"
            f_str = ""
            if r.get("final"):
                f_tool = r[r["final"]]["tool"] if r["final"] in ("A", "B") else "없음"
                f_str = f" → 최종: <b>{html.escape(f_tool)}</b>"
            sides = " / ".join(f"{s}: {r[s]['tool']}·{r[s].get('model') or '?'}{vs.format_meta(r[s])}" for s in ("A", "B") if s in r)
            recent_vs.append(
                f"<li><b>{html.escape(r['id'])}</b> [{html.escape(r.get('kind') or '?')}] {html.escape(cut(r.get('request'), 80))}"
                f"<div class=sub>처음 선택: <b>{html.escape(p_tool)}</b>{f_str} · 이유: {html.escape(cut(r.get('why'), 100))}</div>"
                f"<div class=sub>{html.escape(sides)}</div></li>")
        s3.append("<h3>최근 비교</h3><ul>" + "".join(recent_vs) + "</ul>")
    s3.append("</section>")
    parts.append("".join(s3))

    return ('<!DOCTYPE html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>hmm-hunch 결정 화면</title><style>' + style
            + "main{display:block;max-width:980px}section.card{margin:0 0 28px;padding-top:8px}.sub{font-size:14px;opacity:.78;margin:.2em 0}"
            + ".warn{font-size:13px;background:#ffd84a;color:#101418;padding:2px 7px;border-radius:4px;vertical-align:middle}ul{padding-left:20px}li{margin-bottom:10px}"
            + "</style></head><body><header><h1>hmm-hunch 결정 화면</h1>"
            + f"<p>최근 {days}일 기록과 비교 전적을 근거로 <b>그대로 / 고쳐 / 바꿔</b>를 정합니다. 하나의 총점으로 합치지 않습니다.</p></header>"
            + "<main>" + "".join(parts) + "</main></body></html>")


def show(base, days=14, open_html=True):
    from hmm import NAMES, cut
    since = dt.datetime.now().astimezone() - dt.timedelta(days=days)
    recent_notes, all_notes = load_notes(base, since)
    anomalies = scan_anomalies(since)
    vs_rows = vs.picks(base)
    by_kind = summarize_vs(base, vs_rows)

    print(f"=== hmm-hunch 결정 화면 (최근 {days}일) ===")
    print(f"\n[1] /hmm 메모: 최근 {days}일 {len(recent_notes)}건 (누적 {len(all_notes)}건)")
    note_counts = collections.Counter((NAMES.get(r["agent"], r["agent"]), r.get("model") or "모델 모름") for r in recent_notes)
    for (a, m), n in note_counts.most_common():
        print(f"  - {a} · {m}: {n}번")
    if not note_counts:
        print("  - 없음")

    print(f"\n[2] 로컬 로그 기계적 이상 (최근 {days}일, 0원 실측): {len(anomalies)}건")
    for a in anomalies[:8]:
        print(f"  - {a['day']} {a['tool']} | {a['target']} : {a['summary']}")
    if not anomalies:
        print("  - 뚜렷한 기계적 이상 없음")

    print(f"\n[3] /hmm vs 일의 종류별 전적 (총 {len(vs_rows)}건)")
    if not by_kind:
        print("  - 아직 저장된 비교 없음")
    for kind, info in by_kind.items():
        note = "" if info["enough"] else f" (아직 비교하기엔 표본 부족: {info['count']}/{MIN_SAMPLE}건)"
        print(f"  * {kind} ({info['count']}건){note}")
        for tool, st in sorted(info["tools"].items()):
            wrong_str = f", 확인된 틀림 {st['wrongs']}" if st["checked"] else ""
            print(f"    - {tool}: 참여 {st['runs']}, 그대로 사용 {st['usable']}, 처음 선택 {st['pick']}, 최종 선택 {st['final']}, 번복됨 {st['flipped_away']}{wrong_str}")

    out_path = os.path.join(base, "report.html")
    vs.write(out_path, render_html(days, recent_notes, all_notes, anomalies, vs_rows, by_kind))
    if open_html:
        vs.show(out_path)
    print(f"\n화면: {out_path}")
    return 0
