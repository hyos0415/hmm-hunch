#!/usr/bin/env python3
"""python3 tests/test_hmm.py : 스냅샷, Codex 어댑터, 도구 사용 실측, /hmm report를 가짜 도구와 가짜 로그로 시험한다."""
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILL = os.path.join(ROOT, "skills", "hmm")
sys.dont_write_bytecode = True

FAKE_CLAUDE = """#!%s
import json, os, sys
req = sys.stdin.read()
sid = "claude-sess-1"
log_dir = os.environ["CLAUDE_LOG_DIR"]
with open(os.path.join(log_dir, sid + ".jsonl"), "w", encoding="utf-8") as out:
    out.write(json.dumps({"type": "assistant", "message": {"model": "claude-opus-5-6", "content": [
        {"type": "tool_use", "name": "WebSearch", "input": {}},
        {"type": "tool_use", "name": "Read", "input": {}},
        {"type": "text", "text": "claude 답"}]}}) + "\\n")
print(json.dumps({"result": "claude 답", "session_id": sid, "modelUsage": {"claude-opus-5-6": {"costUSD": 1}}}))
"""

FAKE_CODEX = """#!%s
import json, os, sys
req = sys.stdin.read()
if os.environ.get("CODEX_BAD_MODEL"):
    print(json.dumps({"type": "error", "message": "The 'gpt-6.2-sol' model is not supported when using Codex with a ChatGPT account."}))
    sys.exit(1)
try:
    open("codex-wrote", "w").write("x")
    sys.exit(2)  # 샌드박스에서 쓰기가 막혀야 정상
except OSError:
    pass
print(json.dumps({"type": "thread.started", "thread_id": "codex-thread-1"}))
print(json.dumps({"type": "item.completed", "item": {"id": "i1", "type": "web_search"}}))
print(json.dumps({"type": "item.completed", "item": {"id": "i2", "type": "mcp_tool_call", "tool": "read_file"}}))
print(json.dumps({"type": "item.completed", "item": {"id": "i3", "type": "agent_message", "text": "codex 답: " + req.strip()}}))
"""


def main():
    bad = total = 0

    def check_(name, ok):
        nonlocal bad, total
        total += 1
        bad += not ok
        print("OK  " if ok else "FAIL", name)

    with tempfile.TemporaryDirectory() as tmp:
        tmp = os.path.realpath(tmp)
        for d in ("bin", "work", "home", "clogs", "alogs/agy-sess-1"):
            os.makedirs(f"{tmp}/{d}", exist_ok=True)
        for name, body in (("claude", FAKE_CLAUDE), ("codex", FAKE_CODEX)):
            p = f"{tmp}/bin/{name}"
            with open(p, "w", encoding="utf-8") as out:
                out.write(body % sys.executable)
            os.chmod(p, 0o755)

        # 가짜 Claude 로그(스냅샷 + 기계적 이상 테스트용)
        with open(f"{tmp}/clogs/c-snap.jsonl", "w", encoding="utf-8") as out:
            out.write(json.dumps({"type": "user", "origin": {"kind": "human"}, "message": {"content": "설계 다시 봐줘"}}) + "\n")
            out.write(json.dumps({"type": "assistant", "message": {"model": "claude-opus-5-6", "content": [{"type": "text", "text": "알겠습니다. 설계를 고쳐볼게요."}]}}) + "\n")
            out.write(json.dumps({"type": "user", "origin": {"kind": "human"}, "message": {"content": "/hmm 자꾸 딴소리함"}}) + "\n")
            out.write(json.dumps({"type": "user", "isCompactSummary": True, "message": {"content": "summary"}}) + "\n")
            out.write(json.dumps({"type": "user", "isCompactSummary": True, "message": {"content": "summary2"}}) + "\n")
            out.write(json.dumps({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "TaskStop"}]}}) + "\n")
            out.write(json.dumps({"type": "result", "result": "You've hit your 5-hour limit"}) + "\n")

        # 가짜 Antigravity 로그(스냅샷 + 기계적 이상 테스트용)
        with open(f"{tmp}/alogs/agy-sess-1/transcript.jsonl", "w", encoding="utf-8") as out:
            out.write(json.dumps({"type": "USER_INPUT", "source": "USER_EXPLICIT", "content": "<USER_REQUEST>\n블로그 구조 잡아줘\n</USER_REQUEST>"}) + "\n")
            out.write(json.dumps({"type": "PLANNER_RESPONSE", "model": "gemini-4-neon-high", "content": "3단계 구조로 제안합니다."}) + "\n")
            out.write(json.dumps({"type": "USER_INPUT", "source": "USER_EXPLICIT", "content": "<USER_REQUEST>\n/hmm 너무 길게 씀\n</USER_REQUEST>"}) + "\n")
            for _ in range(5):
                out.write(json.dumps({"type": "GENERIC", "status": "ERROR", "exit_code": 1}) + "\n")

        env = dict(
            os.environ,
            PATH=f"{tmp}/bin:" + os.environ["PATH"],
            HMM_FILE=f"{tmp}/home/log.jsonl",
            HMM_CLAUDE_LOGS=f"{tmp}/clogs/*.jsonl",
            HMM_AGY_LOGS=f"{tmp}/alogs/*/transcript.jsonl",
            HMM_NO_OPEN="1",
            CLAUDE_LOG_DIR=f"{tmp}/clogs",
        )

        def call(args, text="", **more):
            done = subprocess.run([sys.executable, "-B", SKILL + "/hmm.py"] + args, input=text,
                                  capture_output=True, text=True, cwd=f"{tmp}/work", env=dict(env, **more))
            return done.returncode, done.stdout + done.stderr

        # 1. /hmm add 스냅샷 (Claude + Antigravity 모두 /hmm 자체는 건너뛰고 직전 대화를 저장)
        code, out = call(["add", "--session", "c-snap"], "자꾸 딴소리함\n")
        check_("Claude /hmm add가 직전 대화 스냅샷을 저장한다", code == 0 and "직전 대화 저장" in out)
        code, out = call(["add"], "너무 길게 씀\n")
        check_("Antigravity /hmm add가 직전 대화 스냅샷을 저장한다", code == 0 and "gemini-4-neon-high" in out and "직전 대화 저장" in out)
        with open(f"{tmp}/home/log.jsonl", encoding="utf-8") as handle:
            rows = [json.loads(line) for line in handle if line.strip()]
        check_("Claude 스냅샷에 /hmm이 아닌 직전 질문과 답이 남는다",
               rows[0]["last_user"] == "설계 다시 봐줘" and "설계를 고쳐볼게요" in rows[0]["last_assistant"])
        check_("Antigravity 스냅샷에서 USER_REQUEST 태그가 벗겨지고 직전 대화가 남는다",
               rows[1]["last_user"] == "블로그 구조 잡아줘" and "3단계 구조" in rows[1]["last_assistant"])

        # 2. --tools 검증 및 Codex 어댑터 실동작·오류 안내·도구 실측
        code, out = call(["vs", "--tools", "claude,claude"], "테스트 요청")
        check_("같은 도구 2개는 거부한다", code == 1 and "서로 다른 2개" in out)
        code, out = call(["vs", "--tools", "claude,codex"], "테스트 요청", CODEX_BAD_MODEL="1")
        check_("Codex 미지원 모델 오류 시 무료 모델 힌트를 안내한다", code == 1 and "HMM_CODEX_MODEL=gpt-6-luna" in out)
        code, out = call(["vs", "--tools", "claude,codex"], "테스트 요청", HMM_CODEX_MODEL="gpt-6-luna")
        check_("Claude + Codex 비교가 샌드박스 안에서 통과한다", code == 0 and not os.listdir(f"{tmp}/work"))
        number = out.split()[1]
        with open(f"{tmp}/home/vs/{number}/answer.json", encoding="utf-8") as handle:
            ans = json.load(handle)
        by_tool = {ans[s]["tool"]: ans[s] for s in ("A", "B")}
        check_("Claude 도구 사용 횟수가 세션 로그에서 실측된다", by_tool["Claude Code"]["tool_uses"] == {"search": 1, "read": 1, "other": 0})
        check_("Codex 모델과 도구 사용 횟수가 JSONL에서 실측된다",
               by_tool["Codex"]["model"] == "gpt-6-luna" and by_tool["Codex"]["tool_uses"] == {"search": 1, "read": 1, "other": 0})

        code, out = call(["pick", number, "--pick", "A", "--usable", "A", "--kind", "방향 정하기"], "더 명확해서\n")
        check_("pick 출력에 소요 시간과 도구 사용 횟수가 함께 보인다", code == 0 and "검색 1, 읽기 1" in out and "초" in out)
        code, out = call(["final", number, "--pick", "B"], "사실 확인 후 바꿈\n")
        check_("final로 선택 번복이 저장된다", code == 0 and "처음 A, 사실 확인 뒤 B" in out)

        # 3. /hmm report (비용 0원 결정 화면 + v2 check.json 틀림 집계)
        with open(f"{tmp}/home/vs/{number}/check.json", "w", encoding="utf-8") as out:
            json.dump({"v": 2, "claims": [{"side": "A", "result": "틀림"}, {"side": "B", "result": "맞음"}]}, out)
        code, out = call(["report", "--days", "14", "--no-open"])
        check_("report가 터미널 요약과 HTML을 만든다", code == 0 and os.path.exists(f"{tmp}/home/report.html"))
        check_("report가 기계적 이상(한도·TaskStop·압축·AGY 오류)을 잡는다",
               "한도 도달 1회" in out and "TaskStop" in out and "압축 2회" in out and "오류/실패 5회" in out)
        check_("report가 일의 종류별 전적과 표본 부족·번복·확인된 틀림을 보여 준다",
               "방향 정하기 (1건)" in out and "표본 부족: 1/3건" in out and "번복됨 1" in out and "확인된 틀림 1" in out)
        with open(f"{tmp}/home/report.html", encoding="utf-8") as handle:
            page = handle.read()
        check_("report HTML에 메모 스냅샷·기계적 이상·전적표가 모두 들어간다",
               all(x in page for x in ("설계 다시 봐줘", "한도 도달 1회", "방향 정하기", "표본 부족 (1/3건)")))

    print(f"\n{total - bad}/{total}")
    return bad > 0


if __name__ == "__main__":
    sys.exit(main())
