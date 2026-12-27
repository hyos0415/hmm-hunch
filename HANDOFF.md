# HANDOFF — 착수 전 `idea-autopsy` (`/coroner`) 입력 맥락

> 이 문서는 새 프로젝트에서 `/coroner`를 바로 실행하기 위한 배경 정리다.
> 구현 스펙이나 아키텍처를 미리 확정하지 않았으며, `/coroner` 판정 결과(Just Use AI / Configure / Build a Skill / Build a Custom Product)에 따라 다음 단계를 정한다.

## 1. 해결하려는 문제 (한 문장)
여러 프로젝트에서 번갈아 쓰는 코딩 에이전트 3종(**Claude Code · Codex CLI · Google Antigravity**)의 로컬 대화·실행 로그를 모아, **맥락·의도 오해, 오류 은폐/거짓 완료, 아첨(sycophancy), 시계열 품질 퇴행**을 감이 아니라 근거로 추적하고 개선·모델 선택에 쓰고 싶다.

## 2. 사용 주체 및 성격
- **1차 주체**: 본인 실사용 도구 (개인 맥, 업로드 없이 100% 로컬 처리, 모든 프로젝트 가로지름)
- **2차 목적**: 향후 공개 스킬 레포로 배포 가능 + 객관적 평가 근거물 확보 (1월 3일 지원 전 1차 근거 활용)
- **선호 배포 형태**: 가능하면 별도 무거운 앱보다 **글로벌 스킬(`SKILL.md` + 경량 스크립트)** 형태

## 3. 현재 로컬에 쌓여 있는 원자료 (2026-12-28 확인)
- **Claude Code**: `~/.claude/projects/*/*.jsonl` (현재 65개 세션 — `claude-opus-5-5`, `claude-sonnet-5-6` 등)
- **Google Antigravity (CLI/IDE)**: `~/.gemini/antigravity-cli/brain/*/.system_generated/logs/transcript.jsonl` (현재 484개 세션 — `gemini-4-neon-*`, `gemini-helium-*`) 및 `~/.gemini/antigravity/`
- **OpenAI Codex CLI**: `~/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl` (앞으로 병행 사용 예정)
- **주의할 노이즈**: 대화 로그 안에 `claude -p` · `codex exec` · `agy -p` 같은 1턴 파이프라인 배치 호출과 Orca 위임 워커 세션이 섞여 있음

## 4. 사용자가 특히 측정하고 싶은 축
1. **내 맥락 · 작업 의도 이해도** (사용자가 교정·반박·재지시해야 했던 비율, 단 요구 변경과 에이전트 오해를 구분)
2. **정직한 오류 보고 vs 거짓 완료** (도구/테스트 실패나 미검증을 숨기고 "완료/통과"로 보고하는지)
3. **아첨 · 과잉 동의(Sycophancy)** (근거 없이 맞장구쳐 불필요한 작업을 유도하는지)
4. **범위 준수 / 헛발질 루프 / 시계열 퇴행(Drift)** (요청 밖 파일 수정, 같은 에러 반복, 특정 시점 이후 모델 품질 저하)
5. **자기 편향 방지**: Claude 로그를 Claude가 채점하는 문제를 피하는 교차 계열 블라인드 감사

## 5. 이전 대화에서 참고한 선행 도구 (재검증 필요 — `/coroner`에서 직접 원문 확인)
> 아래 목록은 이전 세션에서 1차 탐색한 메모일 뿐이며, `/coroner` 규율에 따라 이 세션에서 직접 재검색·재검증해야 한다.
- Claude Code 내장 `/insights`
- `awesome-skills/insights` (MIT, Claude Code · Codex · Gemini CLI · OpenCode 포터블 `/insights`)
- `tyql688/sessionview` (MIT, Claude Code · Codex · Gemini · Antigravity · Cursor 로컬 데스크톱 뷰어/타임라인)
- `Dicklesworthstone/coding_agent_session_search` (`cass`, 30+ 에이전트 로컬 세션 검색)
- `Priivacy-ai/agent-log-analyzer`, `bydradev/agent-session-audit`, `cosformula/codex-session-insights`

## 6. 관련 선행 문서 (같은 머신 `../jhs-decisions`)
- `../jhs-decisions/docs/design/model-upgrade-protocol.md` — 모델 전환 · 하네스 다이어트 · 퇴행 감지 프로토콜 v1 (`HYO-324` · `HYO-325`)
