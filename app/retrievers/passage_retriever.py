"""Find the few lines in project documents that answer a plain-language question.

The other retrievers pick whole sections for a coding task. This one is for
"what did we decide about X?": it cuts documents into list items, table rows and
paragraphs, ranks them with BM25, and returns short passages with line numbers.

Standard library only, deterministic, no network, writes nothing to disk.
It is lexical search: a question that shares no words (or aliases) with the
document will not be answered.
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+(.+)")
ITEM = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+|^\s*\|")
LIST_MARK = re.compile(r"^(?:[-*+]|#{1,6})\s+")
FENCE = re.compile(r"^\s*(?:```|~~~)")
TABLE_RULE = re.compile(r"\s*\|[\s|:\-]+")
LINE_BREAK = re.compile(r"\r\n|\r|\n")
RUN = re.compile(r"[a-z0-9]+(?:[._-][a-z0-9]+)*|[가-힣]+")
MAX_LINES = 12
MAX_CHARS = 900
MIN_CANDIDATES = 60

# Korean particles and verb endings, removed so that "설정을" and "설정" match.
SUBJECT_PARTICLE = re.compile(r"[은는이가을를]$")
PARTICLE = re.compile(
    r"(?:에서는|에서도|으로는|에게서|이라는|라는|까지|부터|에서|에게|한테|으로|처럼|보다|마다|이나|하고|이랑|랑"
    r"|은|는|이|가|을|를|의|에|도|로|와|과|만|나)$"
)
ENDING = re.compile(
    r"(?:하나요|했나요|인가요|되나요|됐나요|있나요|했더라|했던|하기로|했잖아|했지|했어|하는|하던|합니다|했다|한다|이다"
    r"|됩니다|된다|한|할|해서|해도|해야|하면|하려고|됐지|됐어|되던|된|돼|되도|였어|였지|인지|나요|던|거야|려고"
    r"|으면|면|아서|어서)$"
)
# Words that shape a question but say nothing about its topic.
QUESTION_WORDS = frozenset(
    """어떻게 어떤 어느 언제 어디 어디서 누가 누구 무엇 무엇인가요 무슨 뭐 뭐가 뭐로 뭘로 뭐야 뭐였지 뭐였어 왜
    얼마 얼마나 얼마야 얼마였지 몇 며칠 며칠에 며칠치 몇이야 하나요 했나요 인가요 되나요 나오나요 그거 이거 저거 거야
    그런 그랬잖아 그랬던 하기로 했더라 했지 했어 결정했나요 정했지 정하기로 됐지 있어 있나요 있다 없어 알려 알려줘
    주세요 말해 해줘 우리 우리쪽 지금 지금은 현재 최종 아직도 혹시 근데 그냥 그대로 거 것 건 걸 거로 걸로 수 때 쪽
    쪽에 쪽은 적어두는 보관하나요 쓰지 않나요 이상하다 대체 정도 나왔던 나왔어 나온 왔어 나요 까지 갖고 걸려 걸렸어
    썼는지 남아 동안 받는 되냐고 물어본 써도 못하게 이름 이름은 날짜 날짜와 시각 시각을 다시 방법 문제 문제가 것이
    것은 좀 잘 안 못 더 다 또 꼭 그 이 저 내 네 제 할 한 된 될 돼 해 함 됨 등 및 전 후 중 데 게 지 줘 봐 와 나 너
    붙여 개까지 번 한번 돌리는 넣기로
    a an the of in is are was were to and or do does did we our what when where which who why how""".split()
)
DEFAULT_SYNONYMS = (
    "이미지 그림 사진", "답장 회신 답변", "안드로이드 android apk", "깨지면 깨짐 손상 손상되어 깨진",
    "되살려 복구 복원", "메모리 ram", "컴퓨터 pc", "휴대폰 스마트폰 폰 모바일", "데이터 자료",
    "켜는 시작 기동 실행", "지워 지우는 삭제 폐기", "저장된 저장 db", "한마디 슬로건 문구", "사이트 웹 웹사이트",
    "검수 리뷰 검토", "비용 돈 요금 결제", "테스트 시험", "자동 자동화", "이유 근거 원인", "댓글 코멘트",
    "하얀 흰 백지", "초 시간", "영상 동영상 비디오", "업로드 공개 게시", "오류 에러 error", "설정 옵션 config",
    "제목 타이틀", "첫 최초", "주기 간격",
)  # fmt: skip
# Curated documents first, raw material last. A mild preference, not a filter.
CURATED_DOC = re.compile(r"(?:^|/)(?:README|ROADMAP|DECISIONS|KNOWN_ISSUES|CHANGELOG|BENCHMARKS)[^/]*$", re.IGNORECASE)
RAW_DOC = re.compile(r"/raw|raw\.md$|/reports/|transcript", re.IGNORECASE)
LOG_DOC = re.compile(r"DEVLOG|/research/|/daily/", re.IGNORECASE)
ASKS_NUMBER = re.compile(r"몇|얼마|언제|며칠|시각|날짜|시간|how (?:many|much|long|often)|\bwhen\b", re.IGNORECASE)
HAS_NUMBER = re.compile(
    r"(?<!\d)\d{1,12}\s*(?:개|일|초|분|시간|회|건|원|명|%|편|달러|GB|MB|주|월|년|days?|hours?|minutes?|seconds?)"
    r"|\d{4}-\d\d-\d\d|\d:\d\d"
)


@dataclass(frozen=True)
class Aliases:
    """Project vocabulary supplied by the user, e.g. everyday names for a product.

    ``groups``: words that mean the same thing.
    ``phrases``: when the phrase appears in a question, add the mapped words.
    """

    groups: tuple[tuple[str, ...], ...] = ()
    phrases: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Passage:
    path: str
    start_line: int
    end_line: int
    text: str
    heading: str
    score: float = 0.0


@dataclass
class _Entry:
    passage: Passage
    context: str
    terms: dict[str, float] = field(default_factory=dict)
    length: int = 0


def load_aliases(path: Path) -> Aliases:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, RecursionError) as exc:
        raise ValueError(f"Cannot read alias file {path}: {exc}") from exc
    groups = data.get("groups", []) if isinstance(data, dict) else None
    phrases = data.get("phrases", {}) if isinstance(data, dict) else None
    if (
        not isinstance(groups, list)
        or not all(isinstance(group, list) and all(isinstance(word, str) for word in group) for group in groups)
        or not isinstance(phrases, dict)
        or not all(isinstance(value, str) for value in phrases.values())
    ):
        raise ValueError(f'Alias file {path} must look like {{"groups": [["a", "b"]], "phrases": {{"phrase": "words"}}}}')
    return Aliases(
        groups=tuple(tuple(word.lower() for word in group) for group in groups),
        phrases={key.lower(): value.lower() for key, value in phrases.items() if key.strip()},
    )


def split_passages(path: str, text: str) -> list[tuple[Passage, str]]:
    """Cut a document into (passage, surrounding context) pairs."""
    found: list[tuple[Passage, str]] = []
    headings: dict[int, str] = {}
    buffer: list[str] = []
    start = 1
    parent = table_head = previous = ""
    fenced = False

    def flush(end: int) -> None:
        body = "\n".join(buffer).strip()
        if body and not re.fullmatch(r"[\s|:\-]+", body):
            heading = " > ".join(headings[level] for level in sorted(headings))
            near = parent if buffer[0].startswith((" ", "\t")) else ""
            if body.startswith("|"):
                near = f"{near} {table_head}"
            found.append((Passage(path, start, end, body, heading), near))
        buffer.clear()

    lines = LINE_BREAK.split(text)
    for number, line in enumerate(lines, 1):
        is_fence = bool(FENCE.match(line))
        heading = None if fenced or is_fence else HEADING.match(line)
        if heading:
            flush(number - 1)
            level = len(heading[1])
            for deeper in [key for key in headings if key >= level]:
                del headings[deeper]
            headings[level] = heading[2].strip()
            start, parent, table_head, previous = number, "", "", line
            buffer.append(line)
            continue
        if not line.strip():
            flush(number - 1)
            previous = line
            continue
        new_item = not fenced and bool(ITEM.match(line))
        if buffer and (new_item or len(buffer) >= MAX_LINES or sum(map(len, buffer)) > MAX_CHARS):
            flush(number - 1)
        if not fenced and TABLE_RULE.fullmatch(line):
            table_head = previous
        if not buffer:
            start = number
        if new_item and not line.startswith((" ", "\t", "|")):
            parent = line[:200]
        buffer.append(line)
        previous = line
        if is_fence:
            fenced = not fenced
    flush(len(lines))
    return found


def index_terms(text: str) -> list[str]:
    """Latin words plus Korean two-character pieces (no morphological analyser needed)."""
    terms: list[str] = []
    for run in RUN.findall(text.lower()):
        if run[0] >= "가":
            terms += [run[i : i + 2] for i in range(len(run) - 1)] or [run]
            continue
        terms.append(run)
        parts = re.split(r"[._-]", run)
        if len(parts) > 1:
            terms += [part for part in parts if len(part) > 1]
    return terms


def stem(word: str) -> str:
    for pattern in (ENDING, PARTICLE):
        shorter = pattern.sub("", word)
        if len(shorter) >= 2:
            word = shorter
    return word


class PassageIndex:
    """In-memory index over (path, text) documents."""

    K1 = 1.2
    B = 0.5
    MIN_LENGTH = 20
    HEADING_WEIGHT = 0.5
    CONTEXT_WEIGHT = 0.3
    PATH_WEIGHT = 0.3
    SYNONYM_WEIGHT = 0.7
    GUESS_WEIGHT = 0.4
    COVERAGE_WEIGHT = 0.5
    NUMBER_WEIGHT = 0.3
    MAX_PER_FILE = 2

    def __init__(self, documents: Iterable[tuple[str, str]], aliases: Aliases | None = None) -> None:
        self.aliases = aliases or Aliases()
        self.synonyms: dict[str, set[str]] = defaultdict(set)
        for group in (*(tuple(line.split()) for line in DEFAULT_SYNONYMS), *self.aliases.groups):
            for word in group:
                self.synonyms[word] |= set(group) - {word}

        self.entries: list[_Entry] = []
        self.postings: dict[str, list[int]] = defaultdict(list)
        for path, text in documents:
            for passage, context in split_passages(path, text):
                self._add(_Entry(passage, context))
        self.average_length = sum(entry.length for entry in self.entries) / max(1, len(self.entries)) or 1.0

    def _add(self, entry: _Entry) -> None:
        terms: dict[str, float] = dict(Counter(index_terms(entry.passage.text)))
        entry.length = int(sum(terms.values()))
        extra: dict[str, float] = {}
        for text, weight in (
            (entry.passage.heading, self.HEADING_WEIGHT),
            (entry.context, self.CONTEXT_WEIGHT),
            (entry.passage.path, self.PATH_WEIGHT),
        ):
            for term in set(index_terms(text)):
                extra[term] = max(extra.get(term, 0.0), weight)
        for term, weight in extra.items():
            terms[term] = terms.get(term, 0.0) + weight
        entry.terms = terms
        for term in terms:
            self.postings[term].append(len(self.entries))
        self.entries.append(entry)

    def search(self, question: str, top_k: int = 5) -> list[Passage]:
        if top_k < 1:
            return []
        question = question.lower()
        scores: Counter[int] = Counter()
        covered: Counter[int] = Counter()
        possible = 0.0
        for word, alternatives in self._concepts(question):
            best, full = self._word_scores(word)
            for other, weight in alternatives.items():
                for entry_id, value in self._word_scores(other)[0].items():
                    best[entry_id] = max(best.get(entry_id, 0.0), weight * value)
            possible += full
            for entry_id, value in best.items():
                scores[entry_id] += value
                covered[entry_id] += min(full, value)

        ranked: list[tuple[float, int]] = []
        for entry_id, score in scores.items():
            ranked.append((score * (1 + self.COVERAGE_WEIGHT * covered[entry_id] / possible), entry_id))
        ranked.sort(key=lambda item: (-item[0], item[1]))
        return self._select(ranked, top_k, bool(ASKS_NUMBER.search(question)))

    def excerpt(self, passage: Passage, question: str, limit: int = 300) -> str:
        """The part of a long passage that mentions the most topic words."""
        text = " ".join(passage.text.split())
        if len(text) <= limit:
            return text
        lowered = text.lower()
        spots: list[tuple[int, int]] = []
        for number, (word, others) in enumerate(self._concepts(question.lower())):
            for form in (word, *others):
                spots += [(match.start(), number) for match in re.finditer(re.escape(form), lowered)]
        spots.sort()
        room = max(1, limit - 2)  # leave space for the ellipses
        best_start = best_count = left = right = 0
        inside: Counter[int] = Counter()
        for begin in (0, *(max(0, min(at - room // 4, len(text) - room)) for at, _ in spots)):
            while right < len(spots) and spots[right][0] < begin + room:
                inside[spots[right][1]] += 1
                right += 1
            while left < right and spots[left][0] < begin:
                inside[spots[left][1]] -= 1
                left += 1
            count = sum(1 for amount in inside.values() if amount)
            if count > best_count:
                best_start, best_count = begin, count
        cut = text[best_start : best_start + room].strip()
        return (("…" if best_start else "") + cut + ("…" if best_start + room < len(text) else ""))[:limit]

    def _concepts(self, question: str) -> list[tuple[str, dict[str, float]]]:
        """Topic words of the question, each with the weighted other ways of saying it."""
        added = [words for phrase, words in self.aliases.phrases.items() if phrase in question]
        question = " ".join([question, *added])
        concepts: dict[str, dict[str, float]] = {}
        for run in RUN.findall(question):
            if run in QUESTION_WORDS:
                continue
            word = stem(run) if run[0] >= "가" else run
            also: set[str] = set()
            if len(word) == 2 and SUBJECT_PARTICLE.search(word):
                # "돈이" may be "돈" plus a particle, or a word of its own such as "초가".
                if word in self.postings:
                    also = {word[0], *self.synonyms.get(word[0], ())} if word[0] in self.synonyms else set()
                elif word[0] in self.synonyms or word[0] in self.postings:
                    word = word[0]
            if len(word) < 2 and word.isascii() and word not in self.synonyms:  # the "s" of "what's"
                continue
            if word in QUESTION_WORDS or word in concepts:
                continue
            same = self.synonyms.get(word, set()) | self.synonyms.get(run, set())
            weights = {**dict.fromkeys(sorted(also), self.GUESS_WEIGHT), **dict.fromkeys(sorted(same), self.SYNONYM_WEIGHT)}
            weights.pop(word, None)
            concepts[word] = weights
        return list(concepts.items())

    def _word_scores(self, word: str) -> tuple[dict[int, float], float]:
        terms = index_terms(word)
        if not terms:
            return {}, 0.0
        found: dict[int, float] = defaultdict(float)
        full = 0.0
        total = len(self.entries)
        for term in terms:
            posting = self.postings.get(term, ())
            rarity = math.log(1 + (total - len(posting) + 0.5) / (len(posting) + 0.5)) if posting else 8.0
            full += rarity
            for entry_id in posting:
                entry = self.entries[entry_id]
                count = entry.terms[term]
                length = max(entry.length, self.MIN_LENGTH) / self.average_length
                weight = count * (self.K1 + 1) / (count + self.K1 * (1 - self.B + self.B * length))
                found[entry_id] += rarity * min(1.6, weight)
        # A long Korean word yields many pieces; keep it from outweighing the others.
        scale = len(terms) ** 0.5
        return {entry_id: value / scale for entry_id, value in found.items()}, full / scale

    def _select(self, ranked: list[tuple[float, int]], top_k: int, asks_number: bool) -> list[Passage]:
        candidates: list[Passage] = []
        seen: set[str] = set()
        for score, entry_id in ranked:
            passage = self.entries[entry_id].passage
            key = LIST_MARK.sub("", " ".join(passage.text.split()))
            if key in seen:
                continue
            seen.add(key)
            score *= document_weight(passage.path)
            if asks_number and HAS_NUMBER.search(passage.text):
                score *= 1 + self.NUMBER_WEIGHT
            candidates.append(
                Passage(passage.path, passage.start_line, passage.end_line, passage.text, passage.heading, round(score, 4))
            )
            if len(candidates) >= max(top_k * 6, MIN_CANDIDATES):
                break
        candidates.sort(key=lambda item: -item.score)
        per_file: Counter[str] = Counter()
        first: list[Passage] = []
        rest: list[Passage] = []
        for passage in candidates:
            per_file[passage.path] += 1
            (first if per_file[passage.path] <= self.MAX_PER_FILE else rest).append(passage)
        return (first + rest)[:top_k]


def document_weight(path: str) -> float:
    if CURATED_DOC.search(path):
        return 1.0
    if RAW_DOC.search(path):
        return 0.6
    return 0.8 if LOG_DOC.search(path) else 0.95
