import json
import time

import pytest

from app.cli import main
from app.retrievers.passage_retriever import Aliases, PassageIndex, load_aliases, split_passages

GUIDE = """# 운영 안내

## 백업

- 자동 백업: 하루 한 번, 최근 7개 보관
- 복원: 앱을 끄고 파일을 복사한다

## 서버

| 항목 | 값 |
| --- | --- |
| 시작 시간 | 2.3초 |
| 메모리 | 76 MB |
"""


def find(documents, question, **kwargs):
    return PassageIndex(documents, **kwargs).search(question, 3)


def test_question_in_plain_korean_finds_the_line():
    top = find([("docs/guide.md", GUIDE), ("docs/other.md", "# 기타\n\n- 회의는 월요일")], "자동 백업은 몇 개까지 보관하나요?")[0]

    assert (top.path, top.start_line, top.end_line) == ("docs/guide.md", 5, 5)
    assert top.heading == "운영 안내 > 백업"


def test_table_row_is_returned_alone_with_its_line_number():
    top = find([("docs/guide.md", GUIDE)], "서버 켜는 데 몇 초 걸려?")[0]

    assert top.text == "| 시작 시간 | 2.3초 |"
    assert top.start_line == 12


def test_unrelated_question_returns_nothing():
    assert find([("docs/guide.md", GUIDE)], "zebra crossing") == []
    assert find([("docs/guide.md", GUIDE)], "그거 뭐였지?") == []
    assert find([], "백업") == []


def test_aliases_connect_everyday_names_to_document_words():
    documents = [("a.md", "- Falcon 배포는 금요일 금지"), ("b.md", "- 점심은 금요일 피자")]
    question = "결제 창 언제 올리면 안 돼?"

    assert all(item.path != "a.md" for item in find(documents, question))
    aliased = find(documents, question, aliases=Aliases(phrases={"결제 창": "falcon"}))
    assert aliased[0].path == "a.md"
    grouped = find(documents, "매 알려줘 falconry", aliases=Aliases(groups=(("falconry", "falcon"),)))
    assert grouped[0].path == "a.md"


def test_heading_marks_inside_code_fences_are_not_headings():
    text = "# 제목\n\n```sh\n# 설치 주석\nrun me\n```\n\n끝 문단"

    assert {passage.heading for passage, _ in split_passages("a.md", text)} == {"제목"}


def test_line_numbers_cover_long_paragraphs_without_gaps():
    text = "\n".join(f"줄 {number} 내용" for number in range(1, 31))
    ranges = [(passage.start_line, passage.end_line) for passage, _ in split_passages("a.md", text)]

    assert ranges == [(1, 12), (13, 24), (25, 30)]


def test_repeated_text_is_shown_once_and_one_file_does_not_fill_the_list():
    copied = [(f"copy{number}.md", "- 배포 창은 금요일") for number in range(4)]
    assert len(find(copied, "배포 창")) == 1

    crowded = [("a.md", "\n".join(f"- 배포 창 메모 {word}" for word in ("가나", "다라", "마바"))), ("b.md", "- 배포 창 예외 규칙 정리")]
    assert "b.md" in [item.path for item in find(crowded, "배포 창")]


def test_similar_lines_with_different_answers_are_both_kept():
    long_start = "- backup " + "policy " * 25
    documents = [
        ("a.md", "- backup startup 2.3 seconds"),
        ("b.md", "- backup startup 23 seconds"),
        ("c.md", f"{long_start}retention 7 days"),
        ("d.md", f"{long_start}retention 30 days"),
    ]

    assert {item.path for item in PassageIndex(documents).search("backup")} == {"a.md", "b.md", "c.md", "d.md"}


def test_case_that_changes_the_meaning_is_not_a_duplicate():
    assert len(find([("a.md", "- backup target /Data"), ("b.md", "- backup target /data")], "backup target")) == 2
    assert len(find([("a.md", "- backup offset -5"), ("b.md", "* backup offset -5")], "backup offset")) == 1


@pytest.mark.parametrize("line, question", [("제한: 5초", "몇 초?"), ("돈: 100원", "돈이 얼마?"), ("펜: 검정", "펜"), ("펜: 검정", "펜은 뭐야?")])
def test_one_letter_korean_words_match_directly(line, question):
    assert find([("a.md", f"- {line}")], question)[0].path == "a.md"


def test_two_letter_word_is_not_cut_to_one_letter():
    documents = [("roof.md", "- 초가 지붕: 짚으로 만든다"), ("timing.md", "- 초: 서버 시작 시간 3초")]
    assert find(documents, "초가")[0].path == "roof.md"

    documents = [("a.md", "- 돈이 든다"), ("b.md", "- 서버 비용: 100원")]
    assert find(documents, "서버 돈이 얼마?")[0].path == "b.md"


def test_one_letter_korean_words_use_synonyms_and_aliases():
    assert find([("a.md", "- 시작 시간: 2.3")], "몇 초?")[0].path == "a.md"
    assert find([("a.md", "- 비용: 100원")], "돈이 얼마?")[0].path == "a.md"
    assert find([("a.md", "- tablet 지원")], "펜 되나요?", aliases=Aliases(groups=(("펜", "tablet"),)))[0].path == "a.md"
    # Two-letter words that have synonyms must stay whole.
    assert find([("a.md", "- 영상 길이 8분")], "영상 길이?")[0].path == "a.md"
    assert find([("a.md", "- 영상")], "영상")[0].path == "a.md"


@pytest.mark.parametrize("body", ["- " + "backup " * 100_000, "- backup " + "9" * 200_000 + "x", "backup\n|" + " " * 200_000 + "x"], ids=["words", "digits", "spaces"])
def test_huge_lines_do_not_stall_the_search(body):
    started = time.perf_counter()
    index = PassageIndex([("a.md", body)])
    index.excerpt(index.search("backup when?")[0], "backup when?")

    assert time.perf_counter() - started < 10  # quadratic work here takes minutes


def test_curated_document_beats_raw_material_with_the_same_match():
    documents = [("docs/reports/a.md", "- 보관 기간 14일 (초안)"), ("docs/DECISIONS.md", "- 보관 기간 30일 (확정)")]

    assert find(documents, "보관 기간")[0].path == "docs/DECISIONS.md"


def test_excerpt_shows_the_matching_part_of_a_long_line():
    index = PassageIndex([("a.md", "- " + "앞부분 설명 " * 80 + "보관 기간은 30일이다 " + "뒷부분 설명 " * 80)])
    excerpt = index.excerpt(index.search("보관 기간")[0], "보관 기간", 100)

    assert "30일" in excerpt
    assert excerpt.startswith("…") and excerpt.endswith("…")
    assert len(excerpt) <= 100
    assert all(len(index.excerpt(index.search("보관 기간")[0], "보관 기간", limit)) <= limit for limit in range(1, 12))


@pytest.mark.parametrize("body", ["[]", '{"groups": ["ab"]}', '{"phrases": {"a": 1}}', "not json", "[" * 100_000], ids=["list", "group", "phrase", "text", "deep"])
def test_broken_alias_file_is_reported(tmp_path, body, capsys):
    path = tmp_path / "aliases.json"
    path.write_text(body, encoding="utf-8")

    with pytest.raises(ValueError):
        load_aliases(path)
    assert main(["ask", "백업", "--repo-path", str(tmp_path), "--aliases", str(path)]) == 1
    assert "error:" in capsys.readouterr().err


def test_cli_ask_reads_large_documents_hides_secrets_and_writes_nothing(tmp_path, capsys):
    secret = "sk-" + "a" * 24
    filler = "\n".join(f"- 다른 기록 {number}" for number in range(12_000))
    (tmp_path / "DEVLOG.md").write_text(f"{filler}\n- 백업 열쇠 {secret} 보관 30일\n", encoding="utf-8")
    (tmp_path / "code.py").write_text("# 백업 열쇠 보관\n", encoding="utf-8")
    before = sorted(tmp_path.rglob("*"))

    assert (tmp_path / "DEVLOG.md").stat().st_size > 80_000
    assert main(["ask", "백업 열쇠 보관 며칠?", "--repo-path", str(tmp_path), "--json"]) == 0
    result = json.loads(capsys.readouterr().out)

    assert result["document_count"] == 1
    assert result["passages"][0]["start_line"] == 12_001
    assert "30일" in result["passages"][0]["text"]
    assert secret not in json.dumps(result)
    assert sorted(tmp_path.rglob("*")) == before


def test_cli_ask_says_when_nothing_matches(tmp_path, capsys):
    (tmp_path / "a.md").write_text("- 백업 7개\n", encoding="utf-8")

    assert main(["ask", "zebra", "--repo-path", str(tmp_path)]) == 0
    assert "No matching passage in 1 documents." in capsys.readouterr().out


def ask_json(root, question, capsys):
    assert main(["ask", question, "--repo-path", str(root), "--json"]) == 0
    return json.loads(capsys.readouterr().out)["passages"]


def test_cli_ask_hides_a_password_behind_a_byte_order_mark(tmp_path, capsys):
    (tmp_path / "notes.md").write_text("password: swordfish\n", encoding="utf-8-sig")

    assert "swordfish" not in json.dumps(ask_json(tmp_path, "password", capsys))


@pytest.mark.parametrize("name, secret", [("sk-" + "a" * 24, "sk-aaa"), ("docs/password=swordfish", "swordfish")])
def test_cli_ask_hides_a_secret_in_a_file_name(tmp_path, capsys, name, secret):
    (tmp_path / "docs").mkdir()
    (tmp_path / f"{name}.md").write_text("- backup retention 30 days\n", encoding="utf-8")

    passages = ask_json(tmp_path, "backup", capsys)
    assert "30 days" in passages[0]["text"]
    assert secret not in json.dumps(passages)


def test_cli_ask_keeps_line_numbers_after_redaction_and_form_feeds(tmp_path, capsys):
    key = "-----BEGIN PRIVATE " + "KEY-----\nYWJj\nZGVm\n-----END PRIVATE " + "KEY-----"
    (tmp_path / "a.md").write_text(f"# Keys\n{key}\n\f\n- backup retention 30 days\n", encoding="utf-8")

    passages = ask_json(tmp_path, "backup retention", capsys)
    assert (passages[0]["start_line"], passages[0]["end_line"]) == (7, 7)
    assert "YWJj" not in json.dumps(passages)
