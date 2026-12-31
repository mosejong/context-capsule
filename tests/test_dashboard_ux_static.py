import json
import shutil
import subprocess
from pathlib import Path

import pytest


def test_fastapi_ui_shows_loading_in_result_area():
    html = Path("app/web/static/index.html").read_text(encoding="utf-8")
    script = Path("app/web/static/app.js").read_text(encoding="utf-8")

    assert "결과가 여기에 표시됩니다." in html
    assert "생성 중입니다." in html
    assert "요청을 분석하고 있습니다." in html
    assert "입력 내용을 정리하고 있습니다." in script
    assert "관련 파일과 회의 신호를 찾고 있습니다." in script
    assert "위험과 승인 항목을 확인하고 있습니다." in script
    assert "작업 정리본을 만들고 있습니다." in script
    assert "button.disabled = isBusy" in script


def test_fastapi_ui_links_korean_onboarding_and_feedback_loop():
    html = Path("app/web/static/index.html").read_text(encoding="utf-8")
    script = Path("app/web/static/app.js").read_text(encoding="utf-8")

    assert "Context Capsule v0.5.0" in html
    assert "START_HERE_KO.md" in html
    assert "피드백 리뷰" in html
    assert "이 결과가 이상했나요?" in html
    assert "기대한 파일" in html
    assert "다시 쓸 의향" in html
    assert "결과를 보는 순서가 명확했나요?" in html
    assert "작업 흐름 탭이 이해됐나요?" in html
    assert "요약 → 추천 첫 행동 → 근거 파일 → 충돌/위험 → 복붙 프롬프트" in html
    assert "/api/feedback" in script
    assert "/api/feedback-review" in script
    assert "작업 결과 검증" in html
    assert "TASK_CONTRACT.json" in html
    assert "/api/verify-contract" in script
    assert "renderVerification" in script


def test_fastapi_ui_states_target_positioning():
    html = Path("app/web/static/index.html").read_text(encoding="utf-8")
    script = Path("app/web/static/app.js").read_text(encoding="utf-8")
    readme = Path("README.md").read_text(encoding="utf-8")
    target_doc = Path("docs/presentation/target_positioning.md").read_text(encoding="utf-8")

    assert "AI에게 맡기기 전에 작업 범위를 먼저 정리합니다." in html
    assert "신입 개발자" in html
    assert "면접관" in html
    assert "팀장" in html
    assert "무엇을 하고 싶나요?" in html
    assert "프로젝트 폴더 경로" in html
    assert "작업 정리본 만들기" in html
    assert "AI에게 작업 맡기기" in html
    assert "신입 개발자는" in script
    assert "면접관/팀장은" in script
    assert "근거 파일" in html
    assert "금지 범위" in html
    assert "Primary User: Junior Developers" in readme
    assert "Secondary Reader" in readme
    assert "AI가 아무 파일이나 보고 아무렇게나 고치지 않게" in target_doc
    assert "image-generation prompt helpers" in target_doc


def test_fastapi_ui_explains_token_evidence_honestly():
    html = Path("app/web/static/index.html").read_text(encoding="utf-8")
    script = Path("app/web/static/app.js").read_text(encoding="utf-8")

    assert "토큰 절감 원리" in html
    assert "token.estimated_reduction_percent" in script
    assert "token.method" in script
    assert "token.verification_status" in script
    assert "토큰 추정 감소" in script
    assert "실제 결제 토큰이 아니라" in script


def test_fastapi_ui_uses_beginner_friendly_copy():
    html = Path("app/web/static/index.html").read_text(encoding="utf-8")
    script = Path("app/web/static/app.js").read_text(encoding="utf-8")

    assert "작업 정리본" in html
    assert "하고 싶은 작업 입력칸" in html
    assert "내 담당 영역" in html
    assert "내 파트 확인" in script
    assert "추천 첫 행동" in script
    assert "근거 파일" in script
    assert "충돌/위험" in script
    assert "복붙 프롬프트" in script
    assert "서로 다른 성능 수치가 발견됐습니다." in script
    assert "metricConflictCard" in script
    assert "copyToClipboard" in script
    assert "우선 파일" in script
    assert "참고 파일" in script
    assert "전체 후보 자세히 보기" in script
    assert ".first-action" in Path("app/web/static/styles.css").read_text(encoding="utf-8")
    assert "빠른 검색" in html
    assert "균형 검색" in html
    assert "?" in html
    assert "Task request 입력칸" not in html
    assert "외부 LLM" not in html
    assert "하이브리드(hybrid)" not in html
    assert "기본 검색(keyword)" not in html
    assert "작업 패킷 생성 완료" not in script


def test_fastapi_ui_shows_workflow_graph_trace():
    script = Path("app/web/static/app.js").read_text(encoding="utf-8")
    styles = Path("app/web/static/styles.css").read_text(encoding="utf-8")

    assert "작업 흐름" in script
    assert "renderGraphTrace(data.graph_trace)" in script
    assert "어떤 순서로 판단했는지" in script
    assert "현재 단계" in script
    assert "nodeLabel(trace.current_node)" in script
    assert "renderGraphEvidence" in script
    assert "statusLabel" in script
    assert "질문 필요" in script
    assert ".graph-step" in styles
    assert ".graph-blocked" in styles
    assert ".graph-needs_input" in styles
    assert ".status-blocked" in styles
    assert ".status-needs_input" in styles


@pytest.mark.skipif(shutil.which("node") is None, reason="node가 없으면 화면 코드를 실행할 수 없다")
def test_editing_the_contract_or_file_list_clears_the_confirmation():
    completed = subprocess.run(
        ["node", "tests/web_confirmation_state.js", "app/web/static/app.js"], capture_output=True, text=True, encoding="utf-8", timeout=60
    )

    assert completed.returncode == 0, completed.stderr
    sent = json.loads(completed.stdout)
    assert sent == {
        "checked": [True, True],
        "file_list_edited": [False, True],
        "confirmed_again": [True, True],
        "contract_edited": [False, False],
        "fresh_pass": ["PASS", "PASS", False, "verdict-pass"],
        "pass_then_edited": ["다시 검증 필요", "지난 판정", True, "verdict-stale"],
        "verified_again": ["PASS", "PASS", False, "verdict-pass"],
        "edited_while_waiting": ["다시 검증 필요", "지난 판정", True, "verdict-stale"],
        "verified_after_late_answer": ["PASS", "PASS", False, "verdict-pass"],
    }
