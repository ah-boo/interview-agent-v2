"""문서에 적힌 파일 이름이 실제로 있는지 확인한다.

왜 있나: AI 코딩 도구(OpenCode)는 AGENTS.md 와 .opencode/skills 의 글을 그대로 따른다.
문서에 없는 파일 이름이 남아 있으면 그 파일을 찾아 헤매거나 예전 방식으로 만든다.

보는 문서: AGENTS.md, README.md, .opencode/skills/*/SKILL.md, docs/*.md (docs/licenses.md 와 docs/contract/ 는 보지 않는다)
보는 것: 백틱(`) 안의 글 가운데 .py .yaml .yml .toml .txt .md 로 끝나는 파일 경로.
  - < > * { 나 빈칸, 한글이 든 것은 경로가 아니라 예시이므로 건너뛴다.
  - 다른 레포의 경로(OTHER_REPOS 로 시작하는 것)와 ALLOW 에 적은 것은 건너뛴다.
  - 세 레포 공통 문서(번호로 시작하는 이름. 예: 05-open-questions.md)는 다른 레포에 있어 건너뛴다.
  - 경로는 저장소 맨 위, app/, docs/, config/, 그 문서가 있는 폴더 순서로 찾는다.
  - / 가 없는 이름(예: registry.py)은 저장소 어디에든 그 이름의 파일이 있으면 통과한다.
실패하면 문서를 고쳐서 통과시킨다(이 파일의 규칙을 늦추지 않는다).
"""

from __future__ import annotations

import re
from pathlib import Path

from tests.conftest import ROOT

# 일부러 이 저장소 밖의 파일이나 예시를 가리키는 것. 될 수 있는 대로 짧게 두고, 줄마다 까닭을 적는다.
ALLOW: set[str] = set()

# 다른 레포(백엔드 · 프론트 · 공통 문서)의 경로는 여기서 확인할 수 없다
OTHER_REPOS = ("interview-backend", "interview-frontend", "docs-v2", "src/", "db/")

_EXT = re.compile(r"\.(py|yaml|yml|toml|txt|md)$")
_TOKEN = re.compile(r"`([^`\n]+)`")
_SHARED_DOC = re.compile(r"^(docs/)?\d\d-[\w-]+\.md$")
_SKIP_DIRS = {".git", ".venv", "node_modules", "__pycache__", ".pytest_cache", "data"}


def _documents() -> list[Path]:
    docs = [ROOT / "AGENTS.md", ROOT / "README.md"]
    docs += sorted((ROOT / ".opencode" / "skills").glob("*/SKILL.md"))
    docs += [p for p in sorted((ROOT / "docs").glob("*.md")) if p.name != "licenses.md"]
    return [p for p in docs if p.is_file()]


def _all_names() -> set[str]:
    names: set[str] = set()
    for p in ROOT.rglob("*"):
        if p.is_file() and not (_SKIP_DIRS & set(p.relative_to(ROOT).parts)):
            names.add(p.name)
    return names


def _is_path(token: str) -> bool:
    if not _EXT.search(token) or any(c in token for c in "<>*{ "):
        return False
    if re.search(r"[^\x00-\x7f]", token) or token.startswith(("http://", "https://")):
        return False
    if _SHARED_DOC.match(token):  # 세 레포 공통 문서(예: 05-open-questions.md)는 다른 레포에 있다
        return False
    return not token.startswith(OTHER_REPOS) and token not in ALLOW


def test_files_named_in_documents_exist():
    names = _all_names()
    missing: list[str] = []
    for doc in _documents():
        for no, line in enumerate(doc.read_text(encoding="utf-8").splitlines(), start=1):
            for token in _TOKEN.findall(line):
                token = token.strip()
                if not _is_path(token):
                    continue
                bases = [ROOT, ROOT / "app", ROOT / "docs", ROOT / "config", doc.parent]
                if any((b / token).is_file() for b in bases):
                    continue
                if "/" not in token and token in names:
                    continue
                missing.append(f"{doc.relative_to(ROOT).as_posix()}:{no}  {token}")
    assert not missing, "문서에 적힌 파일이 없습니다. 문서의 파일 이름을 지금 코드에 맞게 고쳐 주세요:\n" + "\n".join(missing)
