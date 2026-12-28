# hmm-hunch

> 코딩 에이전트(Claude Code · Antigravity · Codex)를 내 실제 일에 쓰면서 **그대로 쓸지, 고쳐 쓸지, 바꿀지**를 감이 아니라 1차 근거로 정하는 경량 스킬.

상세 명세는 [`SPEC.md`](SPEC.md), 작업 단계는 [`ROADMAP.md`](ROADMAP.md)에 있습니다.

---

## 1. 무엇을 하는 도구인가

하나의 3단계 루프로 동작합니다. 결정은 사람이 하고, 도구는 근거만 모아 보여 줍니다.

| 단계 | 명령 | 하는 일 | AI 호출 |
|---|---|---|---|
| **포착** | `/hmm [메모]` | 이상하다고 느낀 순간을 직전 대화 스냅샷과 함께 로컬 기록 | 0회 |
| **검증** | `/hmm vs` → `pick` → `check` → `final` | 실제 일을 두 도구에 블라인드로 맡겨 먼저 고른 뒤, 도구 사용 실측·경량 원문 대조로 검증 | 실행 2회 (`check` 선택 시 최대 4~5회) |
| **결정** | `/hmm report` | 메모 집계·로컬 로그 기계적 이상·일의 종류별 전적을 한 화면(터미널+HTML)으로 출력 | 0회 |

---

## 2. 어떻게 구성되어 있나

```text
skills/hmm/
├── SKILL.md       # Claude Code · Antigravity 공용 스킬 정의
├── hmm.py         # CLI 진입점, /hmm 기록·직전 대화 스냅샷 저장
├── vs.py          # 블라인드 비교(macOS sandbox-exec 쓰기 차단), 도구 사용 횟수 실측
├── check.py       # 경량 사실 확인 (충돌 우선 최대 20개 · 코드 단락 발췌 · 반대쪽 반증 탐색)
├── report.py      # 결정 화면 (메모 집계 · 기계적 이상 실측 · 일의 종류별 전적)
└── scorecard.md   # 고른 이유가 말로 안 나올 때 참고하는 채점표
```

- **포착 (`/hmm`):** `~/.hmm/log.jsonl`에 도구·모델·메모와 함께 활성 세션의 직전 내 말·AI 답 스냅샷을 저장해 원본 로그가 지워져도 맥락이 남습니다.
- **검증 (`/hmm vs`):** 두 도구(`claude,agy` 기본, `codex` 선택 가능)에 요청 원문을 그대로 보내고 이름을 가린 동일 서식 HTML로 비교합니다. 고른 뒤에야 정답·모델·소요 시간·실제 검색/파일읽기 호출 횟수를 공개합니다.
- **경량 사실 확인 (`check`):** 고른 뒤 선택 실행합니다. 1차 판정(Claude) 후 반대쪽 도구(Antigravity)가 `틀림`은 반증 탐색, `맞음`은 단락 재확인을 수행하며, 원문에 실제로 있는 인용 문장만 근거로 인정합니다(총 4~5회 상한 고정, 실패 시 자동 재시도 금지).
- **결정 (`/hmm report`):** 총점 순위를 매기지 않고 일의 종류별(`방향 정하기`·`글쓰기`·`알아보기`·`만들기`)로 전적과 표본 부족 여부를 보여 줍니다.

---

## 3. 설치와 사용법 (macOS)

> 호스트 실행과 비교는 **Claude Code · Antigravity** 기준으로 검증했습니다. **Codex**는 비교 대상 어댑터의 기본 실행 흐름만 확인했으며, 유료 플랜 모델 비교는 아직 검증하지 않았습니다.

### 설치
```bash
# 권장: 오픈 에이전트 스킬 CLI (전역 설치)
npx skills add hyos0415/hmm-hunch -g
```

로컬 저장소에서 직접 연결할 경우:
```bash
ln -s "$PWD/skills/hmm" ~/.claude/skills/hmm           # Claude Code
ln -s "$PWD/skills/hmm" ~/.gemini/config/skills/hmm    # Antigravity
ln -s "$PWD/skills/hmm" ~/.codex/skills/hmm            # Codex
```

### 주요 명령어
```bash
# 1) 이상한 순간 남기기 / 모아 보기
/hmm 자꾸 시키지 않은 쪽으로 범위를 넓힘
/hmm list

# 2) 실제 일로 블라인드 비교 (기본: claude,agy)
/hmm vs 이 변경 사항을 동료에게 슬랙으로 공유할 짧은 메시지 써줘

# Codex 포함 비교 (미지정 시 ~/.codex/config.toml 기본 모델 사용)
HMM_CODEX_MODEL=<모델명> python3 <SKILL_DIR>/hmm.py vs --tools claude,codex

# 3) 한 화면 결정 리포트 열기 (터미널 + ~/.hmm/report.html)
/hmm report
```
