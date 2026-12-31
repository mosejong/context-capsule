from __future__ import annotations

import fnmatch
import json
import os
import posixpath
import re
from pathlib import Path, PurePosixPath

from app.schemas.capsule_schema import CapsuleOutput, ExecutionPacket, RiskLevel
from app.schemas.harness_schema import (
    CheckResult,
    ContractViolation,
    TaskContract,
    VerificationResult,
)


PROTECTED_PATH_PATTERNS = {
    "auth": ["**/auth/**", "**/auth.*", "**/*auth*.*", "**/jwt/**", "**/*jwt*.*"],
    "db": ["**/db/**", "**/database/**", "**/migrations/**", "**/*migration*.*"],
    "deploy": ["**/deploy/**", "**/docker-compose*.yml", "**/nginx/**", "**/.github/workflows/**"],
    "secret": [".env", ".env.*", "**/.env", "**/.env.*", "**/*secret*", "**/*credential*"],
}

# 넓은 금지 패턴이 이름만 비슷한 문서(author, secretary)를 막지 않게 빼는 낱말. 문서 파일에만 쓴다.
# authorization, authority처럼 권한 코드에 쓰이는 낱말은 빼지 않는다.
BENIGN_WORDS = {
    "**/*auth*.*": re.compile(r"author(?:s|ed|ing|ship|itative)?(?![a-z])", re.IGNORECASE),
    "**/*secret*": re.compile(r"secretar(?:y|ies|iat)(?![a-z])", re.IGNORECASE),
}

DOCUMENT_SUFFIXES = (".md", ".rst", ".txt")

PROTECTED_ALIASES = {
    "auth": ("auth", "authentication", "login", "jwt", "인증", "로그인"),
    "db": ("db", "database", "schema", "migration", "데이터베이스", "스키마", "마이그레이션"),
    "deploy": ("deploy", "deployment", "docker", "nginx", "배포"),
    "secret": (".env", "secret", "credential", "api key", "token", "시크릿", "자격증명"),
}

NEGATIVE_BOUNDARY_PATTERN = re.compile(
    r"건드리지|수정하지|변경하지|보지\s*마|제외|금지|do\s+not|don't|avoid|exclude",
    re.IGNORECASE,
)


def build_task_contract(
    capsule: CapsuleOutput,
    execution_packet: ExecutionPacket,
    forbidden_rules: list[str] | None = None,
) -> TaskContract:
    allowed_paths = unique(chunk.path for chunk in capsule.relevant_chunks)
    protected = infer_protected_keys(
        capsule.task_request,
        capsule.request_understanding.protected_hints,
        forbidden_rules or [],
    )
    forbidden_paths = unique(
        pattern
        for key in protected
        for pattern in PROTECTED_PATH_PATTERNS.get(key, [])
    )
    approval_required = (
        not execution_packet.auto_start_allowed
        or execution_packet.risk_level in {RiskLevel.HIGH, RiskLevel.BLOCKED}
    )
    return TaskContract(
        task=capsule.task_request,
        allowed_paths=allowed_paths,
        forbidden_paths=forbidden_paths,
        forbidden_rules=forbidden_rules or [],
        acceptance_criteria=execution_packet.acceptance_criteria,
        approval_required=approval_required,
        # 추천이 비어 있어도 켠다. 사람이 나중에 허용 파일을 적고 범위를 고정하면 그대로 지켜져야 한다.
        strict_scope=True,
        scope_confirmed=False,
    )


def verify_task_contract(
    contract: TaskContract,
    changed_paths: list[str],
    check_results: list[CheckResult] | None = None,
    approval_granted: bool = False,
    scope_confirmed: bool = False,
) -> VerificationResult:
    # 원본 표기를 먼저 본다. 줄이고 나면 ``/tmp/a.py``나 ``docs/new/.``도 저장소 안 파일처럼 보인다.
    problems = {
        (raw.strip() if problem else normalize_path(raw)): problem
        for raw, problem in ((raw, path_problem(raw)) for raw in changed_paths if raw.strip())
    }
    normalized_paths = list(problems)
    results_by_name = merge_check_results(check_results or [])
    violations: list[ContractViolation] = []
    unconfirmed_paths: list[str] = []

    for path in normalized_paths:
        if matches_forbidden(normalize_path(path) if problems[path] else path, contract.forbidden_paths):
            violations.append(
                ContractViolation(
                    kind="forbidden_path",
                    path=path,
                    message=f"금지 경로가 변경 목록에 포함됐습니다: {path}",
                )
            )
            continue
        if problems[path]:
            violations.append(
                ContractViolation(
                    kind="outside_scope",
                    path=path,
                    message=f"{problems[path]} 저장소 맨 위부터 적은 파일 경로를 하나씩 적으세요: {path}",
                )
            )
            continue
        if not contract.scope_confirmed:
            if not scope_confirmed and not matches_allowed(path, contract.allowed_paths):
                unconfirmed_paths.append(path)
            continue
        if contract.strict_scope and contract.allowed_paths and not matches_allowed(path, contract.allowed_paths):
            violations.append(
                ContractViolation(
                    kind="outside_scope",
                    path=path,
                    message=f"허용 범위 밖의 파일이 변경됐습니다: {path}",
                )
            )

    if contract.approval_required and not approval_granted:
        violations.append(
            ContractViolation(
                kind="approval_missing",
                message="HIGH/BLOCKED 작업에 필요한 사람 승인이 확인되지 않았습니다.",
            )
        )

    for result in results_by_name.values():
        if result.status == "failed":
            violations.append(
                ContractViolation(
                    kind="check_failed",
                    message=f"검증 항목이 실패했습니다: {result.name}",
                )
            )

    missing_checks = [
        name
        for name in contract.required_checks
        if name not in results_by_name or results_by_name[name].status == "not_run"
    ]
    if not normalized_paths:
        missing_checks.insert(0, "changed_paths")
    scope_pending = not contract.scope_confirmed and not scope_confirmed
    blocked = any(
        violation.kind in {"forbidden_path", "outside_scope", "approval_missing", "check_failed"}
        for violation in violations
    )
    if blocked:
        verdict = "BLOCKED"
        next_action = "위반 파일을 되돌리거나 사람 승인을 받고, 실패한 검증을 다시 실행하세요."
    elif missing_checks or scope_pending:
        verdict = "WARN"
        steps = []
        if scope_pending:
            steps.append("자동으로 추천한 범위는 아직 사람이 확인하지 않았습니다. 바뀐 파일 목록을 직접 보고 작업 범위로 확인하세요")
        if missing_checks:
            steps.append(f"아직 실행하지 않은 검증을 완료하세요: {', '.join(missing_checks)}")
        next_action = ". ".join(steps)
    else:
        verdict = "PASS"
        next_action = "계약 범위와 필수 검증을 통과했습니다. 변경 내용을 사람이 최종 검토하세요."

    return VerificationResult(
        verdict=verdict,
        changed_paths=normalized_paths,
        violations=violations,
        unconfirmed_paths=unconfirmed_paths,
        check_results=list(results_by_name.values()),
        missing_checks=missing_checks,
        next_action=next_action,
        summary=(
            f"변경 파일 {len(normalized_paths)}개, 위반 {len(violations)}개, "
            f"미실행 검증 {len(missing_checks)}개"
            + (f", 추천 범위 밖(확인 필요) {len(unconfirmed_paths)}개" if scope_pending else "")
        ),
    )


def load_task_contract(path: Path | str) -> TaskContract:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    return TaskContract.model_validate(payload)


def infer_protected_keys(task: str, protected_hints: list[str], forbidden_rules: list[str]) -> list[str]:
    keys: list[str] = []
    for hint in protected_hints:
        hint_lower = hint.lower()
        for key, aliases in PROTECTED_ALIASES.items():
            if key in hint_lower or any(alias in hint_lower for alias in aliases):
                keys.append(key)

    for text in [task, *forbidden_rules]:
        lowered = text.lower()
        clauses = re.split(r"[\n,;]|(?:그리고|하지만|대신)", lowered)
        for clause in clauses:
            if not NEGATIVE_BOUNDARY_PATTERN.search(clause) and text == task:
                continue
            for key, aliases in PROTECTED_ALIASES.items():
                if any(alias in clause for alias in aliases):
                    keys.append(key)
    return unique(keys)


def save_task_contract(contract: TaskContract, path: Path | str) -> Path:
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(contract.model_dump_json(indent=2), encoding="utf-8")
    return output


def matches_allowed(normalized: str, patterns: list[str]) -> bool:
    """허용 범위(``normalize_path``를 한 번 거친 경로를 받는다): 저장소 맨 위부터 정확히 맞아야 한다. 대소문자는 같은 파일로 취급하는 Windows에서만 무시한다."""
    if normalized == ".." or normalized.startswith("../") or is_absolute_location(normalized):
        return False
    if normalized.endswith("/"):
        return False  # 폴더만 적히면 안에 금지 파일이 있는지 알 수 없다. 파일 목록이 필요하다.
    if os.name == "nt":
        normalized = normalized.lower()
        patterns = [pattern.lower() for pattern in patterns]
    return any(
        normalized == normalize_path(pattern)
        or re.fullmatch(glob_regex(normalize_path(pattern)), normalized)
        for pattern in patterns
    )


def matches_forbidden(normalized: str, patterns: list[str]) -> bool:
    """금지 경로(``normalize_path``를 한 번 거친 경로를 받는다): 놓치지 않는 쪽으로 넓게 맞춘다.

    적힌 그대로와 소문자로 바꾼 것을 모두 보고, 맨 앞 ``/``는 개수와 상관없이 무시한다.
    """
    path = normalized.lstrip("/")
    # Windows는 ``.env::$DATA``, ``.env.``을 ``.env``와 같은 파일로 연다.
    plain = re.sub(r"(?<=[^/. ])[. ]+(?=/|$)", "", re.sub(r"(?<=[^/]):[^/]*", "", path))
    if plain != path and matches_forbidden(plain, patterns):
        return True
    for pattern in patterns:
        rule = collapse_path(normalize_path(pattern).lstrip("/"))
        if not rule:
            continue
        benign = BENIGN_WORDS.get(rule.lower()) if path.lower().endswith(DOCUMENT_SUFFIXES) else None
        candidate = benign.sub("", path) if benign else path
        if forbidden_match(candidate, rule) or forbidden_match(candidate.lower(), rule.lower()):
            return True
    return False


def forbidden_match(path: str, rule: str) -> bool:
    return (
        path == rule
        or re.fullmatch(glob_regex(rule), path) is not None
        or fnmatch.fnmatchcase(path, rule)
        or (bool(path) and PurePosixPath(path).match(rule))
    )


def glob_regex(pattern: str) -> str:
    """``**/``는 폴더 0개 이상, ``**``는 전부, ``*``·``?``·``[ab]``는 한 폴더 안에서만 맞는 정규식으로 바꾼다."""
    table = {"**/": "(?:.*/)?", "**": ".*", "*": "[^/]*", "?": "[^/]"}
    regex = ""
    for part in re.split(r"((?<![^/])\*\*/|\*\*|\*|\?|\[!?\]?[^\]/]*\])", pattern):
        if part in table:
            regex += table[part]
        elif part.startswith("[") and part.endswith("]"):
            regex += f"(?!/){fnmatch.translate(part)[:-2]}"  # 끝의 \Z만 뗀다
        else:
            regex += re.escape(part)
    return f"(?s:{regex})"


def path_problem(raw: str) -> str | None:
    """바뀐 파일 하나로 볼 수 없는 표기면 이유를 돌려준다. 줄이기 전 원본을 받는다."""
    cleaned = raw.strip().replace("\\", "/")
    if cleaned.startswith("/") or re.match(r"[A-Za-z]:", cleaned):
        return "저장소 기준이 아닌 절대 경로입니다."
    if ":" in cleaned:
        return "콜론(:)이 든 경로는 다른 파일을 가리킬 수 있습니다."
    if cleaned.rsplit("/", 1)[-1] in {"", ".", ".."}:
        return "폴더라서 안에 무엇이 바뀌었는지 알 수 없습니다."
    if normalize_path(cleaned).startswith("../"):
        return "저장소 밖 경로입니다."
    return None


def merge_check_results(check_results: list[CheckResult]) -> dict[str, CheckResult]:
    """같은 이름의 결과가 여러 개면 가장 나쁜 것을 남긴다. 실패 기록이 뒤에 온 통과로 지워지면 안 된다."""
    severity = {"passed": 0, "not_run": 1, "failed": 2}
    merged: dict[str, CheckResult] = {}
    for result in check_results:
        kept = merged.get(result.name)
        if kept is None or severity[result.status] > severity[kept.status]:
            merged[result.name] = result
    return merged


def is_absolute_location(path: str) -> bool:
    """``C:/...``나 ``//server/...``처럼 저장소 기준이 아닌 위치인지 본다."""
    return path.startswith("//") or re.match(r"[A-Za-z]:", path) is not None


def normalize_path(path: str) -> str:
    cleaned = path.strip().replace("\\", "/")
    if is_absolute_location(cleaned):
        return cleaned  # 줄이면 저장소 안 경로처럼 보일 수 있어 그대로 둔다
    return collapse_path(cleaned.lstrip("/"))


def collapse_path(cleaned: str) -> str:
    """``.``과 ``..``을 푼다. 빈칸으로 시작하는 폴더 이름도 있으므로 여기서는 빈칸을 지우지 않는다."""
    normalized = posixpath.normpath(cleaned) if cleaned else "."
    if normalized == ".":
        return ""
    # git은 새 폴더를 ``db/``처럼 알려 준다. 끝의 ``/``를 지우면 ``**/db/**``에서 빠진다.
    return normalized + "/" if cleaned.endswith("/") else normalized


def unique(values) -> list[str]:
    return list(dict.fromkeys(value for value in values if value))
