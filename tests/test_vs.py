#!/usr/bin/env python3
"""python3 tests/test_vs.py : 가짜 claude와 agy로 /hmm vs를 시험한다. 네트워크를 쓰지 않는다. 맥에서만 돈다."""
import contextlib, io, json, os, re, subprocess, sys, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILL = os.path.join(ROOT, "skills", "hmm")
sys.dont_write_bytecode = True
sys.path.insert(0, SKILL)
import check, hmm, vs  # noqa: E402,F401

FAKE = """#!%s
import json, os, re, sys
name = os.path.basename(sys.argv[0]); box = os.environ["BOX"]
asked = sys.stdin.read() if name == "claude" else [a for a in sys.argv if a.startswith("--print=")][0][8:]
STAGES = {"select": "검증할 핵심 주장을", "search": "읽을 공식 문서", "first": "주장이 사실인지", "right": "원문의 단락만 보고", "wrong": "반증 탐색을 하라"}
stage = next((k for k, v in STAGES.items() if v in asked), None)
def limit():
    print(json.dumps({"is_error": True, "result": "You've hit your 5-hour limit · resets 10pm"})); sys.exit(1)
def reply(text):
    if name == "claude": print(json.dumps({"result": text, "session_id": "s", "modelUsage": {"small": {"costUSD": 1}, "big": {"costUSD": 9}}}))
    else: print(json.dumps({"conversation_id": "none", "status": "SUCCESS", "response": text}))
    if not text: sys.stderr.write("permission denied")
if stage:
    open(box + "/" + stage + ".asked", "w").write(asked)
    open(box + "/" + stage + ".argv", "w").write(json.dumps([a for a in sys.argv[1:] if not a.startswith("--print=")]))
    open(box + "/calls", "a").write(name + ":" + stage + "\\n")
    plan = json.load(open(box + "/plan.json"))
    if stage in plan.get("fail", []):
        if name == "claude": limit()
        reply(""); sys.exit(0)
    got = plan.get(stage, [])
    if isinstance(got, dict):
        got = [dict(got[claim], n=int(n)) for n, claim in re.findall(r"(?m)^(\\d+)\\. (.+)$", asked) if claim in got]
    reply(json.dumps(got, ensure_ascii=False)); sys.exit(0)
open(box + "/" + name + ".asked", "w").write(asked)
open(box + "/" + name + ".count", "a").write("x")
try:
    open("made-by-" + name, "w").write("x"); wrote = "yes"
except OSError: wrote = "no"
open(box + "/" + name + ".wrote", "w").write(wrote)
reply("" if os.environ.get("EMPTY") == name else name + "의 답")
"""
ASK = "-첫 줄 \"따옴표\" $HOME `ls` *별*\n둘째 줄 <b> source.md"
TABLE = "# 제목\n| 가 | 나 |\n|---|---|\n| **1** | `a|b`<i> |\n\n- 하나\n  - 둘\n```\n*그대로* <x>\n```\n> 인용 *기울임*"


def claim(side, quote, name=None, kind="key", words=()):
    return {"side": side, "quote": quote, "claim": name or quote, "kind": kind, "keywords": list(words)}


def fact_checks(check_, tmp, env, call, read):
    source = tmp + "/work/source.md"
    real = "이것은 원문에 정말로 있는 문장입니다"
    proof = {"quote": real, "source": source}

    def made(number, a, b, request="source.md 를 보고 알려 줘"):
        os.makedirs(f"{tmp}/home/vs/{number}")
        saved = {"cwd": tmp + "/work", "request": request, "A": {"tool": "Claude Code", "text": a}, "B": {"tool": "Antigravity", "text": b}}
        with open(f"{tmp}/home/vs/{number}/answer.json", "w") as out:
            json.dump(saved, out, ensure_ascii=False)
        with open(tmp + "/home/vs.jsonl", "a") as out:
            out.write(json.dumps(dict(saved, id=number, pick="A", usable=[], kind="알아보기", why=""), ensure_ascii=False) + "\n")

    def plan(**stages):
        with open(tmp + "/box/plan.json", "w") as out:
            json.dump(stages, out, ensure_ascii=False)
        if os.path.exists(tmp + "/box/calls"):
            os.remove(tmp + "/box/calls")

    def calls():
        return sorted(read("box/calls").split()) if os.path.exists(tmp + "/box/calls") else []

    def state(number):
        return json.loads(read(f"home/vs/{number}/check.json"))

    def results(number):
        return {c["claim"]: c["result"] for c in state(number)["claims"]}

    def inside(number, fetch):
        """내려받기만 가짜로 바꿔 같은 프로세스에서 돌린다."""
        kept, real_fetch, out = dict(os.environ), check.fetch, io.StringIO()
        os.environ.update(env)
        check.fetch = fetch
        try:
            with contextlib.redirect_stdout(out):
                code = check.check(tmp + "/home", number)
        finally:
            check.fetch = real_fetch
            os.environ.clear()
            os.environ.update(kept)
        return code, out.getvalue()

    # 전체 흐름: 네 갈래 판정
    made("full", "# 가격\n월 요금은 10달러입니다\n무료 저장은 5기가입니다", "# 정책\n환불은 14일 안에 됩니다\n해지는 언제든 됩니다")
    plan(select=[claim("A", "월 요금은 10달러입니다", kind="conflict"), claim("A", "무료 저장은 5기가입니다"),
                 claim("B", "환불은 14일 안에 됩니다"), claim("B", "해지는 언제든 됩니다"), claim("B", "답에 없는 문장", "지어냄"),
                 claim("A", "해지는 언제든 됩니다", "다른 답의 문장")],
         first={"월 요금은 10달러입니다": {"verdict": "틀림", "proofs": [proof], "why": "어긋남"},
                "무료 저장은 5기가입니다": {"verdict": "맞음", "proofs": [proof], "why": "같음"},
                "환불은 14일 안에 됩니다": {"verdict": "맞음", "proofs": [proof], "why": "같음"},
                "해지는 언제든 됩니다": {"verdict": "틀림", "proofs": [{"quote": "이것은 원문에 없는 지어낸 문장입니다", "source": source}], "why": "지어냄"}},
         right={"무료 저장은 5기가입니다": {"verdict": "맞음", "why": "단락과 같음"}, "환불은 14일 안에 됩니다": {"verdict": "틀림", "why": "오독"}},
         wrong={"월 요금은 10달러입니다": {"verdict": "틀림", "why": "반증 없음"}})
    code, out = call(["check", "full", "--yes"], "")
    got = results("full") if code == 0 else {}
    check_("충돌·틀림이 확정된다", got.get("월 요금은 10달러입니다") == "틀림")
    check_("맞음은 단락 재확인을 거쳐 확정된다", got.get("무료 저장은 5기가입니다") == "맞음")
    check_("오독을 잡으면 갈림이다", got.get("환불은 14일 안에 됩니다") == "갈림")
    check_("원문에 없는 근거는 확인 못 함이 된다", got.get("해지는 언제든 됩니다") == "확인 못 함" and "뺀 판정 1개" in out
           and "지어낸 문장" not in read("box/right.asked") + read("box/wrong.asked"))
    check_("답에 없는 주장은 버린다", "버린 주장 2개" in out and len(got) == 4)
    check_("Claude 2회, Antigravity 3회를 넘지 않는다", calls() == ["agy:right", "agy:select", "agy:wrong", "claude:first", "claude:search"]
           and "Claude 2회, Antigravity 3회" in out and state("full")["calls"] == {"Claude Code": 2, "Antigravity": 3} and state("full")["v"] == 2)
    asked = {k: set(re.findall(r"(?m)^\d+\. (.+)$", read(f"box/{k}.asked"))) for k in ("right", "wrong")}
    check_("맞음과 틀림을 나눠 맡긴다", asked == {"right": {"무료 저장은 5기가입니다", "환불은 14일 안에 됩니다"}, "wrong": {"월 요금은 10달러입니다"}}
           and "어긋남" in read("box/wrong.asked"))
    args = {k: json.loads(read(f"box/{k}.argv")) for k in ("select", "search", "first", "right", "wrong")}
    check_("모델과 도구 설정이 단계마다 맞다", all("gemini-4-neon-medium" in args[k] for k in ("select", "right", "wrong"))
           and "WebSearch" == args["search"][-1] and args["first"][-2:] == ["--tools", ""] and "claude-sonnet-5-6" in args["first"])
    picked = read("box/select.asked")
    check_("주장 고르기에 두 답과 절 제목을 함께 준다", all(x in picked for x in ("<답 A>", "<답 B>", "[절: 가격]", "[절: 정책]")))
    check_("1차에는 앞뒤 문맥과 발췌한 단락을 준다", f'<단락 source="{source}">' in read("box/first.asked") and "글의 앞뒤: " in read("box/first.asked"))
    sheet = read("home/vs/full/check.html")
    check_("채점지가 표본 확인임을 밝히고 충돌을 표시한다", all(x in sheet for x in ("표본 확인 (충돌 우선 + 절별 핵심 최대 20개, 호출 상한 4~5회)", "[충돌]", "<details>", "<th>갈림</th>", "Antigravity", "정말로"))
           and "%" not in sheet.split("</style>")[1] and oct(os.stat(f"{tmp}/home/vs/full/check.html").st_mode)[-3:] == "600")
    plan(fail=["select", "search", "first", "right", "wrong"])
    code, out = call(["check", "full"], "")
    check_("끝난 확인은 다시 부르지 않는다", code == 0 and calls() == [] and results("full") == got)

    # 상한
    a = "".join(f"# 절{i}\nA의 {i}번째 값은 {i}00입니다\nA의 {i}번째 기한은 {i}일입니다\n" for i in range(10))
    b = a.replace("A의", "B의")
    many = [claim(s, f"{s}의 {i}번째 {w}", kind="key") for s in "AB" for i in range(10) for w in (f"값은 {i}00입니다", f"기한은 {i}일입니다")]
    clash = [dict(x, kind="conflict") for x in many if x["quote"].startswith("B의 9") or x["quote"].startswith("A의 9")]
    made("cap", a, b)
    plan(select=[x for x in many if x["quote"] not in [c["quote"] for c in clash]] + clash)
    code, out = call(["check", "cap", "--yes"], "")
    kept = state("cap")["claims"] if code == 0 else []
    check_("충돌을 먼저 채우고 20개로 자른다", len(kept) == 20 and sum(c["kind"] == "conflict" for c in kept) == 4)
    check_("두 답과 절을 고르게 채운다", [sum(c["side"] == s for c in kept) for s in "AB"] == [10, 10] and len({(c["side"], c["at"]) for c in kept if c["kind"] == "key"}) == 16)
    flood = [{"side": s, "kind": "conflict", "at": 0, "i": i} for s, n in (("A", 30), ("B", 30)) for i in range(n)]
    check_("충돌만 많아도 두 답을 번갈아 자른다", [sum(c["side"] == s for c in check.choose(flood)) for s in "AB"] == [10, 10])
    check_("맞음·틀림이 없으면 교차 검증을 부르지 않는다", calls() == ["agy:select", "claude:first", "claude:search"])

    # 실패: 자동으로 다시 하지 않고, 사용자가 다시 하면 남은 단계만 한다
    made("fail", "월 요금은 10달러입니다", "환불은 14일 안에 됩니다")
    base = {"select": [claim("A", "월 요금은 10달러입니다"), claim("B", "환불은 14일 안에 됩니다")],
            "first": {"월 요금은 10달러입니다": {"verdict": "틀림", "proofs": [proof]}, "환불은 14일 안에 됩니다": {"verdict": "맞음", "proofs": [proof]}},
            "right": {"환불은 14일 안에 됩니다": {"verdict": "맞음"}}, "wrong": {"월 요금은 10달러입니다": {"verdict": "틀림"}}}
    plan(**base, fail=["select"])
    code, out = call(["check", "fail"], "")
    check_("고르기가 실패하면 한 번만 부르고 알린다", code == 1 and "permission denied" in out and calls() == ["agy:select"])
    plan(**base, fail=["search"])
    code, out = call(["check", "fail"], "")
    check_("한도에 걸리면 알아듣게 알린다", code == 1 and "사용량 한도에 걸림. You've hit your 5-hour limit" in out and calls() == ["agy:select", "claude:search"])
    plan(**base, fail=["first"])
    code, out = call(["check", "fail"], "")
    check_("다시 하면 고른 주장은 두고 남은 단계만 한다", code == 1 and calls() == ["claude:first", "claude:search"])
    plan(**base, fail=["right", "wrong"])
    code, out = call(["check", "fail"], "")
    check_("교차 검증이 실패하면 확정하지 않고 알린다", code == 0 and "맞음 재확인 실패" in out and "반증 탐색 실패" in out
           and set(results("fail").values()) == {"확인 못 함"} and calls().count("agy:right") == calls().count("agy:wrong") == 1)
    plan(**base)
    code, out = call(["check", "fail"], "")
    check_("남은 교차 검증만 이어서 한다", code == 0 and calls() == ["agy:right", "agy:wrong"] and sorted(results("fail").values()) == ["맞음", "틀림"])

    # 예전 형식
    made("old", "월 요금은 10달러입니다", "환불은 14일 안에 됩니다")
    with open(f"{tmp}/home/vs/old/check.json", "w") as out:
        json.dump([{"side": "A", "first": None}], out)
    with open(f"{tmp}/home/vs/old/docs.json", "w") as out:
        json.dump(["https://old.example.com/"], out)
    plan(**base, fail=["select"])
    code, out = call(["check", "old"], "")
    check_("고르기가 실패하면 예전 결과를 그대로 둔다", code == 1 and json.loads(read("home/vs/old/check.json")) == [{"side": "A", "first": None}]
           and "old.example.com" in read("home/vs/old/docs.json"))
    plan(**base)
    code, out = call(["check", "old"], "")
    check_("예전 형식이 남아 있으면 검색부터 새로 한다", code == 0 and state("old")["v"] == 2 and "claude:search" in calls()
           and "old.example.com" not in read("box/search.asked"))
    check_("예전 결과는 -v1 이름으로 남는다", json.loads(read("home/vs/old/check-v1.json")) == [{"side": "A", "first": None}]
           and "old.example.com" in read("home/vs/old/docs-v1.json"))

    # 인용 주소가 많아도 검색으로 다시 고를 수 있다
    cited = [f"https://c.example.com/{i}" for i in range(10)]
    made("many-urls", "월 요금은 10달러입니다 " + " ".join(cited), "환불은 14일 안에 됩니다")
    plan(**base, search=[cited[5]] + [f"https://s.example.com/{i}" for i in range(7)])
    fetched = []
    inside("many-urls", lambda where, request, cwd: fetched.append(where) or (["받은 문서 %s. " % where * 100]))
    web = [x for x in fetched if x.startswith("https://")]
    check_("인용 주소가 많아도 검색이 고른 것을 받는다", set(cited[:4] + [cited[5]]) <= set(web) and len(web) <= 12)
    asked = read("box/search.asked")
    check_("꼭 받지 않는 인용 주소는 골라도 되는 것으로 알려 준다", cited[5] in asked.split("<답에 인용된 다른 주소")[1]
           and cited[5] not in asked.split("<답에 인용된 다른 주소")[0])

    # 인용 주소, 긴 문서, 반증
    a = "월 요금은 10달러입니다 ([가격](https://a.example.com/price))\n저장은 500기가입니다"
    b = "환불은 14일 안에 됩니다. 근거는 https://b.example.com/refund를 보세요.\n해지는 언제든 됩니다"
    made("web", a, b, "https://r.example.com/doc 을 참고해서 알려 줘")
    filler = "상관없는 안내 문장이 이어집니다. " * 40
    long = filler * 150 + "먼곳표식 " + filler * 30 + "Pro plan monthly price is 12 dollars for everyone. " + filler * 150
    short = "plan details and storage quota, refund window, cancel anytime. " + filler * 3
    old = "Pro plan monthly price is 12 dollars for everyone"
    new = "The legacy plan still costs 10 dollars per month"
    docs = {"https://a.example.com/price": long, "https://s.example.com/new": "검색으로 찾은 문서. " + filler * 3,
            "https://b.example.com/refund": short, "https://r.example.com/doc": short + "둘째",
            "https://counter.example.com/legacy": filler + new + ". " + filler}
    fetched = []

    def fake_fetch(where, request, cwd):
        fetched.append(where)
        return [docs[where]] if where in docs else []

    bad = {"verdict": "틀림", "proofs": [{"quote": old, "source": "https://a.example.com/price"}], "why": "값이 다름"}
    wrong = {"월 요금은 10달러입니다": {"verdict": "맞음", "proofs": [{"quote": new, "source": "https://counter.example.com/legacy"}], "why": "옛 요금제"},
             "저장은 500기가입니다": {"verdict": "맞음", "proofs": [{"quote": "This sentence was made up by the model", "source": "https://counter.example.com/legacy"},
                                                              {"quote": real, "source": source}], "why": "지어냄"},
             "환불은 14일 안에 됩니다": {"verdict": "맞음", "why": "다르게 읽음"}}
    plan(select=[claim("A", "월 요금은 10달러입니다", words=["monthly price", "요금"]), claim("A", "저장은 500기가입니다"),
                 claim("B", "환불은 14일 안에 됩니다"), claim("B", "해지는 언제든 됩니다")],
         search=["https://s.example.com/new", "https://a.example.com/price"],
         first={k: bad for k in ("월 요금은 10달러입니다", "저장은 500기가입니다", "환불은 14일 안에 됩니다")}, wrong=wrong)
    code, out = inside("web", fake_fetch)
    check_("답과 요청에 인용된 주소를 거저 모은다", set(fetched) >= {"https://a.example.com/price", "https://b.example.com/refund", "https://r.example.com/doc", "https://s.example.com/new"}
           and "https://b.example.com/refund\n" in read("box/search.asked"))
    asked = read("box/first.asked")
    check_("긴 문서는 통째로 넣지 않고 관련 단락만 발췌한다", old in asked and "먼곳표식" not in asked and len(asked) < 25000 < len(long))
    got = results("web") if code == 0 else {}
    proofs = {c["claim"]: c["proofs"] for c in state("web")["claims"]} if code == 0 else {}
    check_("반대쪽이 새 근거로 반증하면 원문을 확인하고 갈림이 된다", got.get("월 요금은 10달러입니다") == "갈림"
           and "https://counter.example.com/legacy" in [p["source"] for p in proofs["월 요금은 10달러입니다"]] and "https://counter.example.com/legacy" in fetched)
    check_("반증 문장이 원문에 없으면 확인 못 함이다", got.get("저장은 500기가입니다") == "확인 못 함" and len(proofs["저장은 500기가입니다"]) == 1
           and source not in fetched)
    check_("근거 없이 해석만 다르면 갈림이다", got.get("환불은 14일 안에 됩니다") == "갈림")
    check_("맞음이 없으면 재확인을 부르지 않는다", calls() == ["agy:select", "agy:wrong", "claude:first", "claude:search"])


def excerpts(check_):
    pad = "아무 관계 없는 글입니다. " * 200
    web = {"https://x.example.com/": pad + "In 2025 nothing happened. " + pad}
    check_("맞는 말이 없으면 엉뚱한 문서를 넣지 않는다", check.snippets_for({"claim": "값은 25개", "keywords": []}, web) == [])
    got = check.snippets_for({"claim": "Quota is 25,000 requests", "keywords": ["quota"]}, {"https://x.example.com/": pad + ("The quota is 25000. " * 500)})
    check_("단락은 겹치지 않게 3개까지만 고른다", len(got) == 3 and sum(len(x["text"]) for x in got) <= 4200
           and all("25000" in x["text"] for x in got))
    check_("짧은 로컬 파일은 말이 안 맞아도 보여 준다", check.snippets_for({"claim": "값", "keywords": []}, {"/a/b.md": "짧은 글"}) == [{"source": "/a/b.md", "text": "짧은 글"}])
    check_("주소에 붙은 괄호와 조사는 뗀다", check.urls_in("(https://a.com/x). https://b.com/y를 **https://c.com/z**") == ["https://a.com/x", "https://b.com/y", "https://c.com/z"])


def main():
    bad = total = 0

    def check_(name, ok):
        nonlocal bad, total
        total += 1
        bad += not ok
        print("OK  " if ok else "FAIL", name)

    with tempfile.TemporaryDirectory() as tmp:
        tmp = os.path.realpath(tmp)
        for name in ("bin", "box", "work", "home"):
            os.mkdir(f"{tmp}/{name}")
        for name in ("claude", "agy"):
            with open(f"{tmp}/bin/{name}", "w") as out:
                out.write(FAKE % sys.executable)
            os.chmod(f"{tmp}/bin/{name}", 0o755)
        env = dict(os.environ, PATH=f"{tmp}/bin:" + os.environ["PATH"], BOX=tmp + "/box", HMM_FILE=tmp + "/home/log.jsonl", HMM_NO_OPEN="1")

        def call(args, text, **more):
            done = subprocess.run([sys.executable, "-B", SKILL + "/hmm.py"] + args, input=text, capture_output=True, text=True,
                                  cwd=tmp + "/work", env=dict(env, **more))
            return done.returncode, done.stdout + done.stderr

        def read(path):
            with open(f"{tmp}/{path}", encoding="utf-8") as handle:
                return handle.read()

        code, out = call(["vs"], "\n")
        check_("시킬 말이 없으면 묻는다", code == 1 and "무엇을 시킬지" in out)
        code, out = call(["vs"], ASK, EMPTY="agy")
        check_("빈 답은 정상 종료여도 실패로 본다", code == 1 and "Antigravity: permission denied" in out and not os.path.exists(tmp + "/home/vs"))
        check_("실패해도 성공한 답은 남긴다", "실패한 쪽만" in out and read("home/vs-half.json").count("claude의 답") == 1)
        code, out = call(["vs"], ASK + "\n")
        check_("다시 하면 실패한 쪽만 돌린다", (read("box/claude.count"), read("box/agy.count")) == ("x", "xx") and not os.path.exists(tmp + "/home/vs-half.json"))
        check_("비교가 끝난다", code == 0)
        check_("두 도구가 같은 말을 글자 그대로 받는다", read("box/claude.asked") == read("box/agy.asked") == ASK)
        check_("지금 폴더에 쓰지 못한다", read("box/claude.wrote") == read("box/agy.wrote") == "no" and not os.listdir(tmp + "/work"))
        number = out.split()[1]
        shown = read(f"home/vs/{number}/index.html")
        check_("출력에 정답이 없다", not any(x in out for x in ("Claude", "Antigravity", "big")))
        check_("페이지에 정답이 없고 두 답이 있다", not any(x in shown for x in ("Claude Code", "Antigravity", "big")) and "claude의 답" in shown and "agy의 답" in shown)
        check_("요청의 태그는 글자로 보인다", "둘째 줄 &lt;b&gt;" in shown)
        check_("없는 번호는 저장하지 않는다", call(["pick", "x", "--pick", "A", "--usable", "none", "--kind", "글쓰기"], "")[0] == 1)
        code, out = call(["pick", number, "--pick", "A", "--usable", "none", "--kind", "글쓰기"], "덜 길어서\n")
        row = json.loads(read("home/vs.jsonl"))
        check_("고른 뒤에 정답을 알려 준다", code == 0 and "Claude Code · big" in out and f"고른 쪽은 {row['A']['tool']}" in out)
        check_("둘 다 못 써도 고른 쪽과 이유가 남는다", (row["pick"], row["usable"], row["why"], row["request"]) == ("A", [], "덜 길어서", ASK)
              and {row["A"]["text"], row["B"]["text"]} == {"claude의 답", "agy의 답"})
        check_("두 번 저장하지 않는다", call(["pick", number, "--pick", "B", "--usable", "B", "--kind", "글쓰기"], "")[0] == 1 and read("home/vs.jsonl").count("\n") == 1)
        check_("본인만 읽을 수 있다", oct(os.stat(f"{tmp}/home/vs/{number}/answer.json").st_mode)[-3:] == "600")

        with open(tmp + "/work/source.md", "w") as out:
            out.write("앞. 이것은 **원문**에 정말로\n있는 문장입니다. 뒤")
        code, out = call(["vs"], "다른 일")
        other = out.split()[1]
        check_("고르기 전에는 사실을 확인하지 않는다", call(["check", other], "")[0] == 1 and not os.path.exists(f"{tmp}/home/vs/{other}/check.html")
               and not os.path.exists(tmp + "/box/calls"))
        fact_checks(check_, tmp, env, call, read)
        check_("마지막 선택은 처음 선택과 따로 남는다", call(["final", number, "--pick", "B"], "틀려서")[0] == 0
               and (lambda r: (r["pick"], r["final"], r["final_why"]))(json.loads(read("home/vs.jsonl").split("\n")[0])) == ("A", "B", "틀려서"))

    excerpts(check_)
    check_("두 도구가 다르면 갈림이다", check.settle("맞음", "틀림") == "갈림" and check.settle("틀림", "확인 못 함") == "확인 못 함")
    check_("절은 제목으로 나누고 코드 안은 나누지 않는다", [n for n, _ in check.sections("앞\n# 하나\n가\n```\n# 코드\n```\n**둘**\n나")] == ["(첫머리)", "하나", "둘"])
    check_("작업 폴더 밖의 파일은 읽지 않는다", check.fetch("/etc/hosts", "요청", ROOT) == [] and check.fetch("/etc/hosts", "/etc/hosts 봐줘", ROOT) != [])
    blocked = 0
    for url in ("https://127.0.0.1/", "https://localhost/", "http://example.com/", "https://192.168.0.1/"):
        try:
            check.guard(url)
        except (OSError, ValueError):
            blocked += 1
    check_("안쪽 주소로는 요청하지 않는다", blocked == 4)
    made = vs.render(TABLE)
    check_("표와 제목을 그린다", "<h3>제목</h3>" in made and "<th>가</th>" in made and "<td><b>1</b></td>" in made)
    check_("코드 안은 건드리지 않는다", "<pre>*그대로* &lt;x&gt;</pre>" in made)
    check_("인용 안의 별표도 답 전체의 문법을 따른다", "<blockquote><p>인용 <i>기울임</i></p></blockquote>" in made)
    check_("슬랙 문법의 별표 하나는 굵게 본다", vs.render("*굵게* 3 * 4") == "<p><b>굵게</b> 3 * 4</p>")
    sides = [vs.page("q", {"A": a, "B": b}) for a, b in ((TABLE, "x"), ("x", TABLE))]
    check_("어느 자리든 같은 서식이다", all(made in s for s in sides))
    print(f"\n{total - bad}/{total}")
    return bad > 0


if __name__ == "__main__":
    sys.exit(main())
