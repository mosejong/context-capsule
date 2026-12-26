import json
from types import SimpleNamespace

import pytest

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
