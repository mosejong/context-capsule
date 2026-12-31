import json
from types import SimpleNamespace

import pytest

from app.schemas.capsule_schema import RiskLevel
from app.schemas.harness_schema import CheckResult, TaskContract
from app.services import harness_service
from app.services.harness_service import (
    PROTECTED_PATH_PATTERNS,
    infer_protected_keys,
    verify_task_contract,
)


def passing_checks():
    return [
        CheckResult(name="scope_review", status="passed"),
        CheckResult(name="test_or_run_result", status="passed"),
        CheckResult(name="acceptance_criteria_review", status="passed"),
    ]


def test_verifier_passes_allowed_change_with_all_checks():
    contract = TaskContract(task="Fix login", allowed_paths=["app/auth.py"])

    result = verify_task_contract(contract, ["app/auth.py"], passing_checks())

    assert result.verdict == "PASS"
    assert not result.violations
    assert not result.missing_checks


def test_verifier_blocks_outside_scope_and_forbidden_path():
    contract = TaskContract(
        task="Fix login",
        allowed_paths=["app/auth.py"],
        forbidden_paths=[".env", "**/db/**"],
    )

    result = verify_task_contract(contract, ["app/auth.py", "app/db/models.py", ".env"], passing_checks())

    assert result.verdict == "BLOCKED"
    assert {item.kind for item in result.violations} == {"forbidden_path"}
    assert {item.path for item in result.violations} == {"app/db/models.py", ".env"}


def test_verifier_warns_when_evidence_is_missing():
    contract = TaskContract(task="Docs", allowed_paths=["README.md"])

    result = verify_task_contract(contract, ["README.md"], [CheckResult(name="scope_review", status="passed")])

    assert result.verdict == "WARN"
    assert result.missing_checks == ["test_or_run_result", "acceptance_criteria_review"]

    no_changes = verify_task_contract(contract, [], passing_checks())
    assert no_changes.verdict == "WARN"
    assert no_changes.missing_checks == ["changed_paths"]


def test_verifier_requires_human_approval_for_guarded_contract():
    contract = TaskContract(task="JWT change", allowed_paths=["app/auth.py"], approval_required=True)

    blocked = verify_task_contract(contract, ["app/auth.py"], passing_checks())
    passed = verify_task_contract(contract, ["app/auth.py"], passing_checks(), approval_granted=True)

    assert blocked.verdict == "BLOCKED"
    assert any(item.kind == "approval_missing" for item in blocked.violations)
    assert passed.verdict == "PASS"


def test_task_contract_json_round_trip():
    contract = TaskContract(task="Docs", allowed_paths=["README.md"])

    loaded = TaskContract.model_validate(json.loads(contract.model_dump_json()))

    assert loaded == contract


def test_contract_safety_infers_auth_and_env_from_negative_korean_context():
    keys = infer_protected_keys("README만 수정하고 auth와 .env는 건드리지 마", [], [])

    assert keys == ["auth", "secret"]


ALL_PROTECTED = [pattern for patterns in PROTECTED_PATH_PATTERNS.values() for pattern in patterns]


@pytest.mark.parametrize(
    "path",
    [
        "auth/login.py",
        "app/Auth/login.py",
        "db/schema.sql",
        ".github/workflows/ci.yml",
        "config/.env.local",
        "docs/../auth/login.py",
        "src/authorization.py",
        "src/oauth_client.py",
        "app/security/authoritative.py",
        "config/secretary.json",
        "app/security/authority.py",
        "app/security/authorities.py",
        "docs/author/../../auth.py",
        "src/author_auth.py",
        "config/client_secret.json",
    ],
)
def test_protected_paths_are_blocked_at_any_depth_and_case(path):
    contract = TaskContract(task="t", allowed_paths=["**"], forbidden_paths=ALL_PROTECTED)

    result = verify_task_contract(contract, [path], passing_checks())

    assert [item.kind for item in result.violations] == ["forbidden_path"]


@pytest.mark.parametrize(
    "path", ["docs/author-guide.md", "docs/metrics_authoritative.md", "docs/secretary-notes.md", "docs/database-guide.md"]
)
def test_similar_words_are_not_treated_as_protected(path):
    contract = TaskContract(task="t", allowed_paths=["docs/**"], forbidden_paths=ALL_PROTECTED)

    assert verify_task_contract(contract, [path], passing_checks()).verdict == "PASS"


def test_explicit_forbidden_pattern_still_blocks_similar_words():
    contract = TaskContract(task="t", allowed_paths=["docs/**"], forbidden_paths=["docs/author*"])

    assert verify_task_contract(contract, ["docs/author-guide.md"], passing_checks()).verdict == "BLOCKED"


@pytest.mark.parametrize(
    ("allowed", "path"),
    [
        ("docs/**", "docs/../app/main.py"),
        ("**", "../other-repo/main.py"),
        ("**", "C:/other-repo/main.py"),
        ("docs/**", "C:/../docs/guide.md"),
        ("docs/**", "//server/share/../../docs/guide.md"),
        ("docs/**", "\\\\server\\share\\..\\..\\docs\\guide.md"),
        ("docs/**", "docs/../ docs/guide.md"),
        ("docs**/*.md", "docsREADME.md"),
        ("docs/*", "docs/new-folder/"),
        ("docs/**", "docs/new-folder/"),
        ("docs/new-folder", "docs/new-folder/"),
        ("src/[ab].py", "src/c.py"),
        ("src[!x]a.py", "src/a.py"),
        ("README.md", "docs/README.md"),
        ("app/*.py", "app/services/harness_service.py"),
    ],
)
def test_allowed_scope_cannot_be_escaped(allowed, path):
    contract = TaskContract(task="t", allowed_paths=[allowed])

    result = verify_task_contract(contract, [path], passing_checks())

    assert [item.kind for item in result.violations] == ["outside_scope"]


@pytest.mark.parametrize(
    ("allowed", "path"),
    [
        ("src/[ab].py", "src/a.py"),
        ("src/[!x].py", "src/a.py"),
        ("app/[slug]/page.tsx", "app/[slug]/page.tsx"),
        ("docs/**", "docs/line\nbreak.md"),
        ("docs/**", "./docs/guide.md"),
        ("docs/**", "docs\\sub\\guide.md"),
    ],
)
def test_allowed_scope_accepts_legitimate_paths(allowed, path):
    contract = TaskContract(task="t", allowed_paths=[allowed])

    assert verify_task_contract(contract, [path], passing_checks()).verdict == "PASS"


def test_folder_name_with_leading_space_stays_forbidden():
    for forbidden in ("**/ docs/**", "docs/../ docs/**"):
        contract = TaskContract(task="t", allowed_paths=["**"], forbidden_paths=[forbidden])

        assert verify_task_contract(contract, ["docs/../ docs/private.txt"], passing_checks()).verdict == "BLOCKED"
        assert verify_task_contract(contract, ["docs/private.txt"], passing_checks()).verdict == "PASS"


@pytest.mark.parametrize(
    ("forbidden", "path"),
    [("[!a]*", "Auth"), ("//docs/**", "docs/a.md"), ("docs/**", "//docs/a.md"), ("**/db/**", "app/db/")],
)
def test_forbidden_patterns_stay_broad_without_strict_scope(forbidden, path):
    contract = TaskContract(task="t", forbidden_paths=[forbidden], strict_scope=False)

    assert verify_task_contract(contract, [path], passing_checks()).verdict == "BLOCKED"


@pytest.mark.parametrize("forbidden", ["docs/..", "//.", "//./", "//docs/..", "./", "."])
def test_forbidden_pattern_that_collapses_to_nothing_is_ignored(forbidden):
    contract = TaskContract(task="t", allowed_paths=["**"], forbidden_paths=[forbidden])

    assert verify_task_contract(contract, ["foo.py"], passing_checks()).verdict == "PASS"


def test_literal_brackets_in_forbidden_path_are_blocked():
    contract = TaskContract(task="t", allowed_paths=["**"], forbidden_paths=["app/[slug]/page.tsx"])

    assert verify_task_contract(contract, ["app/[slug]/page.tsx"], passing_checks()).verdict == "BLOCKED"


@pytest.mark.parametrize(("os_name", "verdict"), [("nt", "PASS"), ("posix", "BLOCKED")])
def test_allowed_path_case_follows_the_operating_system(monkeypatch, os_name, verdict):
    monkeypatch.setattr(harness_service, "os", SimpleNamespace(name=os_name))
    contract = TaskContract(task="t", allowed_paths=["app/main.py"])

    assert verify_task_contract(contract, ["app/Main.py"], passing_checks()).verdict == verdict


def suggested_contract(**overrides):
    fields = {"task": "t", "allowed_paths": ["app/auth.py"], "forbidden_paths": [".env"], "scope_confirmed": False}
    return TaskContract(**{**fields, **overrides})


@pytest.mark.parametrize("allowed", [["app/auth.py"], []])
@pytest.mark.parametrize("strict", [True, False])
def test_suggested_scope_warns_until_a_person_confirms_it(allowed, strict):
    contract = suggested_contract(allowed_paths=allowed, strict_scope=strict)
    changed = ["app/auth.py", "tests/test_auth.py"]

    result = verify_task_contract(contract, changed, passing_checks())

    assert result.verdict == "WARN"
    assert not result.violations
    assert result.unconfirmed_paths == [path for path in changed if path not in allowed]
    assert "확인하세요" in result.next_action

    confirmed = verify_task_contract(contract, changed, passing_checks(), scope_confirmed=True)

    assert confirmed.verdict == "PASS"
    assert not confirmed.unconfirmed_paths


def test_suggested_scope_alone_never_passes():
    result = verify_task_contract(suggested_contract(), ["app/auth.py"], passing_checks())

    assert result.verdict == "WARN"
    assert not result.unconfirmed_paths


UNCHECKABLE_PATHS = [
    "docs/new-folder/",
    "docs/new-folder/.",
    "docs/new-folder/..",
    "docs\\new-folder\\.",
    ".",
    "/",
    "/tmp/outside.py",
    "//server/share/app.py",
    "../other/app.py",
    "C:/other/app.py",
    "C:app.py",
    "app/auth.py::$DATA",
    "app/auth.py:hidden",
]


@pytest.mark.parametrize("path", UNCHECKABLE_PATHS)
@pytest.mark.parametrize("confirmed", [True, False])
def test_scope_confirmation_does_not_cover_uncheckable_paths(path, confirmed):
    result = verify_task_contract(suggested_contract(), [path], passing_checks(), scope_confirmed=confirmed)

    assert result.verdict == "BLOCKED"
    assert [item.kind for item in result.violations] == ["outside_scope"]


def test_scope_confirmation_does_not_loosen_other_rules():
    contract = suggested_contract(approval_required=True)
    failed = passing_checks()[:2] + [CheckResult(name="acceptance_criteria_review", status="failed")]

    result = verify_task_contract(contract, [".env"], failed, scope_confirmed=True)

    assert result.verdict == "BLOCKED"
    assert {item.kind for item in result.violations} == {"forbidden_path", "approval_missing", "check_failed"}


def test_scope_confirmation_does_not_replace_missing_checks():
    result = verify_task_contract(suggested_contract(), ["app/auth.py"], [], scope_confirmed=True)

    assert result.verdict == "WARN"
    assert "test_or_run_result" in result.missing_checks


def test_scope_confirmation_does_not_loosen_a_fixed_scope():
    contract = TaskContract(task="t", allowed_paths=["app/auth.py"])

    result = verify_task_contract(contract, ["app/main.py"], passing_checks(), scope_confirmed=True)

    assert result.verdict == "BLOCKED"
    assert [item.kind for item in result.violations] == ["outside_scope"]


@pytest.mark.parametrize("suggested", [[], ["app/auth.py"]])
def test_generated_contract_can_be_turned_into_a_fixed_scope_as_documented(tmp_path, suggested):
    """추천이 비어 있던 자동 계약도 문서대로 고치면 범위 밖 파일을 막아야 한다."""
    capsule = SimpleNamespace(
        task_request="README 문구 고치기",
        relevant_chunks=[SimpleNamespace(path=path) for path in suggested],
        request_understanding=SimpleNamespace(protected_hints=[]),
    )
    packet = SimpleNamespace(acceptance_criteria=[], auto_start_allowed=True, risk_level=RiskLevel.LOW)
    path = tmp_path / "TASK_CONTRACT.json"
    path.write_text(harness_service.build_task_contract(capsule, packet).model_dump_json(), encoding="utf-8")
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert (saved["scope_confirmed"], saved["strict_scope"]) == (False, True)

    path.write_text(json.dumps({**saved, "allowed_paths": ["README.md"], "scope_confirmed": True}), encoding="utf-8")
    fixed = harness_service.load_task_contract(path)

    assert verify_task_contract(fixed, ["README.md"], passing_checks()).verdict == "PASS"
    for confirmed in (False, True):
        result = verify_task_contract(fixed, ["README.md", "app/other.py"], passing_checks(), scope_confirmed=confirmed)
        assert result.verdict == "BLOCKED"
        assert [item.path for item in result.violations] == ["app/other.py"]


def test_confirmed_contract_with_strict_scope_off_keeps_its_old_meaning():
    contract = TaskContract(task="t", allowed_paths=["README.md"], strict_scope=False)

    assert verify_task_contract(contract, ["app/other.py"], passing_checks()).verdict == "PASS"


def test_contract_saved_before_scope_confirmation_keeps_its_fixed_scope(tmp_path):
    path = tmp_path / "TASK_CONTRACT.json"
    path.write_text(json.dumps({"task": "t", "allowed_paths": ["app/auth.py"]}), encoding="utf-8")

    result = verify_task_contract(harness_service.load_task_contract(path), ["app/main.py"], passing_checks())

    assert result.verdict == "BLOCKED"


@pytest.mark.parametrize("path", UNCHECKABLE_PATHS)
def test_fixed_scope_also_blocks_uncheckable_paths(path):
    contract = TaskContract(task="t", allowed_paths=["**"])

    result = verify_task_contract(contract, ["app/auth.py", path], passing_checks())

    assert result.verdict == "BLOCKED"
    assert [item.kind for item in result.violations] == ["outside_scope"]


@pytest.mark.parametrize(
    "path", [".env::$DATA", ".env:x", ".ENV.", ".env. .", "/.env", "config/.env::$DATA", "secrets./key.txt", "secrets::$INDEX_ALLOCATION/key.txt"]
)
def test_other_names_for_a_forbidden_file_stay_forbidden(path):
    contract = suggested_contract(forbidden_paths=[".env", "**/.env", "secrets/**"])

    result = verify_task_contract(contract, [path], passing_checks(), scope_confirmed=True)

    assert result.verdict == "BLOCKED"
    assert [item.kind for item in result.violations] == ["forbidden_path"]


@pytest.mark.parametrize("statuses", [("failed", "passed"), ("passed", "failed"), ("failed", "not_run", "passed")])
def test_a_failed_check_is_not_erased_by_another_result_with_the_same_name(statuses):
    checks = passing_checks()[1:] + [CheckResult(name="scope_review", status=status) for status in statuses]

    result = verify_task_contract(suggested_contract(), ["app/auth.py"], checks, scope_confirmed=True)

    assert result.verdict == "BLOCKED"
    assert [item.kind for item in result.violations] == ["check_failed"]


def test_repeated_check_that_did_not_run_is_not_counted_as_passed():
    checks = passing_checks() + [CheckResult(name=item.name, status="not_run") for item in passing_checks()]

    result = verify_task_contract(suggested_contract(), ["app/auth.py"], checks, scope_confirmed=True)

    assert result.verdict == "WARN"
    assert result.missing_checks
