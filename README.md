# Context Capsule

AI에게 일을 맡기기 전에, **무엇을 봐야 하는지, 무엇을 건드리면 안 되는지, 어떤 결과가 나와야 하는지** 정리해주는 로컬 작업 인수인계 도구입니다.

```text
대충 말한 작업 요청
-> 관련 파일과 금지 범위 정리
-> 충돌/위험 확인
-> Claude, Codex, ChatGPT에 복붙할 프롬프트 생성
```

현재 공개 버전은 KDT 수강생/신입 개발자/면접 포트폴리오 검증용 public MVP입니다. 2026-07-06 생산성/보안 감사에서 확인된 CLI 경로 하드닝 이슈는 수정·검증했지만, `app/web` 경로와 10k+ 파일 규모 성능은 아직 별도 감사 전입니다. 상업화보다 실제 테스터 피드백과 제품 안정화를 우선합니다.

## 빠른 시작

```text
1. 최신 ZIP 다운로드
   https://github.com/mosejong/context-capsule/releases/latest

2. 압축 해제

3. run_context_capsule.bat 더블클릭

4. 브라우저에서 열기
   http://localhost:8501

5. AI에게 작업 맡기기에서 평소 말투로 입력
   리드미 손보자
   로그인 안돼
   로컬 실행 안돼
   auth는 건드리지 말고 문서만 바꾸자
```

처음이면 [START_HERE_KO.md](./START_HERE_KO.md)만 먼저 보세요.

## 화면 예시

<img src="./docs/assets/screenshots/01_dashboard_first_screen.png" alt="Context Capsule FastAPI local dashboard first screen" width="900">

<details>
<summary>작업 결과와 수치 충돌 예시 보기</summary>

### 작업 결과 요약

<img src="./docs/assets/screenshots/02_work_handoff_summary.png" alt="Context Capsule work handoff summary screen" width="900">

### 수치 충돌/위험 카드

<img src="./docs/assets/screenshots/03_metric_conflict_risk.png" alt="Context Capsule metric conflict risk card screen" width="900">

</details>

## Who It Is For

### Primary User: Junior Developers

- AI에게 어떤 파일을 보여줘야 할지 막막한 사람
- 작업 범위와 금지사항을 먼저 좁히고 싶은 사람
- 팀 프로젝트에서 README, 이슈, 회의록, 작업 브리프를 자주 만드는 사람
- AI가 엉뚱한 파일을 수정하지 않도록 사람이 통제하고 싶은 사람

### Secondary Reader: Team Leads, Interviewers, AI Beginners

- 신입 개발자가 AI를 안전하게 쓰는 방식을 보고 싶은 사람
- 결과물보다 문제 정의, 위험 통제, 검증 습관을 보고 싶은 사람
- AI/RAG/토큰 용어를 몰라도 사용 흐름을 이해해야 하는 사람

## 결과는 이 순서로 봅니다

```text
요약
-> 추천 첫 행동
-> 근거 파일
-> 충돌/위험
-> 복붙 프롬프트
```

- `요약`: Context Capsule이 요청을 어떻게 이해했는지 확인
- `추천 첫 행동`: 지금 바로 무엇부터 보면 되는지 확인
- `근거 파일`: AI나 팀원이 먼저 봐야 할 파일 후보
- `충돌/위험`: 수치 충돌, secret/env, auth/db/deploy 위험 확인
- `복붙 프롬프트`: Claude, Codex, ChatGPT에 넘길 작업 지시문

## 핵심 기능

| 기능 | 설명 |
| --- | --- |
| Request Understanding | `리드미 손보자`, `깃헙 이슈 안됨`, `이거 왜그래?` 같은 실제 말투를 의도/대상/보호영역으로 정규화 |
| Retrieval | 작업과 관련 있는 파일 후보만 선별 |
| Risk & Conflict Check | auth, DB, deploy, secret, 수치 충돌을 사람이 보기 좋게 표시 |
| Work Handoff | AI/팀원/내일의 나/GitHub Issue용 작업 정리본 생성 |
| Scrum/Kickoff/Health | 회의록, 프로젝트 시작 메모, MVP/프로토타입 준비도 점검 |
| Feedback Loop | 테스터 피드백을 저장하고 다음 패치 후보로 정리 |
| Task Contract Verifier | 작업 전 허용/금지 범위를 계약으로 저장하고, 작업 후 웹/CLI/API에서 변경 파일·승인·검증 증거를 읽기 전용으로 판정 |

## 실험 결과

Raw repository prompt와 Context Capsule prompt를 Haiku/Sonnet/Opus로 비교했습니다.

```text
Raw answer accuracy:             20/39 (51.3%)
Context Capsule answer accuracy: 76/90 (84.4%)
Average estimated token reduction: 71.8%
Observed provider spend:          $1.83 total
```

핵심은 “Haiku가 제일 좋다”가 아니라, **컨텍스트가 정리되면 모델 간 성능 차이가 줄어든다**는 점입니다.

자세한 요약: [Experiment One Pager](./docs/presentation/experiment_one_pager.md)

## NVIDIA NIM Provider Lab

v0.5.0에서도 NVIDIA NIM의 OpenAI-compatible endpoint를 Raw vs Capsule 비교 실험에 선택적으로 연결할 수 있습니다.

루트 `.env` 파일에 키를 저장합니다. `.env`는 gitignore 대상입니다.

```env
NVIDIA_API_KEY=...
```

```powershell
.\.venv\Scripts\python.exe scripts\compare_raw_vs_capsule.py `
  --provider nvidia `
  --models nvidia/nemotron-3-ultra-550b-a55b deepseek-ai/deepseek-v4-flash `
  --repos dummy `
  --task-limit 1 `
  --output docs\reports\raw_vs_capsule_nvidia.md
```

이 기능은 기본 실행 경로가 아닙니다. 무료 endpoint는 프로토타입/테스트 용도로만 표현하며, API key는 환경변수에서만 읽고 리포트/metadata에 저장하지 않습니다.

자세한 설명: [NVIDIA NIM Provider Lab](./docs/reference/nvidia_nim_provider.md)

v0.4.0 measured reports:

- [NVIDIA procurement medium repo report](./docs/reports/raw_vs_capsule_nvidia_procurement.md)
- [NVIDIA rainbow-bridge large repo report](./docs/reports/raw_vs_capsule_nvidia_rainbow-bridge.md)

## 문서 찾기

문서가 많아져서 아래 인덱스에서 고르면 됩니다.

| 목적 | 볼 문서 |
| --- | --- |
| 처음 실행 | [START_HERE_KO.md](./START_HERE_KO.md) |
| 테스터에게 보내기 | [docs/operations/kdt_tester_invite.md](./docs/operations/kdt_tester_invite.md) |
| 전체 문서 지도 | [docs/README.md](./docs/README.md) |
| 로컬 실행/ZIP | [docs/local_app.md](./docs/local_app.md) |
| 기술 구조 | [docs/reference/tech_brief.md](./docs/reference/tech_brief.md) |
| 작업 계약 검증 | [docs/reference/task_contract_verifier.md](./docs/reference/task_contract_verifier.md) |
| NVIDIA NIM 실험 | [docs/reference/nvidia_nim_provider.md](./docs/reference/nvidia_nim_provider.md) |
| 실험/검증 | [docs/reports/README.md](./docs/reports/README.md) |
| 릴리즈 기록 | [docs/releases/README.md](./docs/releases/README.md) |

## 개발자용 명령

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pytest -q
```

감사/재현용으로 현재 검증 환경을 고정해서 맞추려면 `requirements.lock`을 사용할 수 있습니다.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.lock
```

로컬 UI:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\run_dashboard.ps1
```

CLI 예시:

```powershell
.\context_capsule_cli.bat doctor --repo-path .
.\context_capsule_cli.bat generate --repo-path . --task "리드미 손보자" --target all --save --json
```

저장된 작업 계약 검증:

```powershell
.\context_capsule_cli.bat verify `
  --contract outputs\...\TASK_CONTRACT.json `
  --changed-file README.md `
  --check scope_review=passed `
  --check test_or_run_result=passed `
  --check acceptance_criteria_review=passed `
  --scope-confirmed `
  --json
```

자동으로 만든 계약의 허용 파일은 추천일 뿐입니다. 바뀐 파일 목록을 직접 본 뒤 `--scope-confirmed`를 붙이세요. 붙이지 않으면 `PASS`가 나오지 않습니다. 이 규칙은 새로 자동 생성한 계약에 적용됩니다. 예전 계약이나 범위를 고정한 계약(`allowed_paths`에 파일을 적고 `scope_confirmed`와 `strict_scope`를 모두 `true`로 둔 계약)은 확인 표시가 필요 없고, 붙여도 범위가 넓어지지 않습니다.

검증기는 파일을 수정하거나 명령을 실행하지 않습니다. 전달받은 변경 경로와 검증 증거를 계약에 대조해 `PASS`, `WARN`, `BLOCKED`로 판정합니다.

릴리즈 ZIP:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\build_release.ps1 -Version 0.5.0
```

## 안전 원칙

- 외부 LLM/API 없이 기본 기능이 동작합니다.
- 알려진 secret/env/credential 토큰 형태와 credential-like `KEY=VALUE` / `KEY: VALUE` 설정값은 출력 전에 마스킹합니다.
- GitHub Issue 생성은 dry-run이 기본이고, 실제 생성은 `--apply`가 필요합니다.
- 자동 수정, 자동 역할 배정, 자동 팀원 평가는 하지 않습니다.
- 토큰 수치는 실제 provider billing이 아니라 local estimate입니다.

## 현재 버전

개발 중인 다음 릴리즈: [v0.5.0](./docs/releases/v0.5.0.md)

GitHub Release: https://github.com/mosejong/context-capsule/releases/latest
