"""새 Agent(dsinterview-agent)의 파일을 이 레포로 들여온다.

    .venv/Scripts/python scripts/sync_dsagent.py <새 Agent 폴더>

- `app/<파일>` → `app/dsagent/<파일>`. import 의 `app.` 을 `app.dsagent.` 으로만 바꾸고 나머지는 그대로 둔다.
  (예외 하나: 설명 글에 예시로 적힌 사설 IP 주소는 이 레포에 두지 않으려고 `llm.example` 로 바꾼다)
- `prompts/<작업>` → `prompts/<작업>`(그대로).
- 우리가 따로 쓴 파일(`llm.py`, `routes/auth.py`, `routes/experienced.py`, `fake_answers.py`, `__init__.py`)은 목록에 없어 덮어쓰지 않는다.
  원본의 `app/llm.py` · `app/routes/auth.py` · `app/routes/experienced.py` · `tests/fakes.py` 가 바뀌었으면 사람이 보고 옮긴다.
  (`routes/experienced.py` 는 원본이 면접 뒤 리포트까지 한 파일이라 면접 전 다섯 경로만 옮겨 적었다)
- 들여오는 범위를 넓힐 때(경력의 면접 중 · 면접 뒤 등)는 아래 두 목록에 더한다.
- **다시 받은 뒤에 손으로 다시 적용할 두 파일(2026-12-28)**: `graphs/new_grad/pre_question.py`(② · ③ 단계가 `per_type.py` 를 부르게),
  `schemas/api.py`(`QuestionShortage` 와 신입 질문 응답의 `shortages`). git diff 로 지워진 줄을 보고 되돌린다. 빠뜨리면 pytest 가 실패한다.
- **2026-12-29 하나 더**: `schemas/backend_data.py` 의 `GenerationSetting.max_questions` 위 끝 20(원본 10. 경력 질문 20개까지).
"""

from __future__ import annotations

import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

FILES = [
    "config.py", "domain.py", "errors.py", "backend.py", "mock_backend.py", "prompts.py",
    "graphs/__init__.py",
    "graphs/new_grad/__init__.py", "graphs/new_grad/pre_report.py", "graphs/new_grad/pre_question.py",
    "graphs/experienced/__init__.py", "graphs/experienced/pre_report.py", "graphs/experienced/pre_question.py",
    "graphs/shared/__init__.py", "graphs/shared/steps.py", "graphs/shared/persona.py", "graphs/shared/regenerate.py",
    "routes/__init__.py", "routes/new_grad.py",
    "schemas/__init__.py", "schemas/api.py", "schemas/backend_data.py", "schemas/common.py", "schemas/llm_output.py",
]
PROMPTS = [
    "key_career/default.md", "key_career/NEW_GRAD/JOB.md", "key_career/NEW_GRAD/PERSONALITY.md",
    "key_career/EXPERIENCED/JOB.md", "key_career/EXPERIENCED/PERSONALITY.md", "first_question_index/default.md",
    "verification/default.md", "question/default.md", "question_regenerate/default.md",
    "follow_up_regenerate/default.md", "persona_question/default.md",
    "evaluation_report/default.md",  # 면접 뒤 리포트의 항목 · 확인할 점(app/graphs/report.py 가 쓴다. 2026-12-25)
]
_IMPORT = re.compile(r"^(\s*from app)(\.| import )", re.MULTILINE)


def main(source: Path) -> None:
    for name in FILES:
        text = (source / "app" / name).read_text(encoding="utf-8")
        target = ROOT / "app" / "dsagent" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        text = re.sub(r"http://\d+\.\d+\.\d+\.\d+:\d+/v1", "http://llm.example:8000/v1", text)
        target.write_text(_IMPORT.sub(r"\1.dsagent\2", text), encoding="utf-8", newline="\n")
    for name in PROMPTS:
        target = ROOT / "prompts" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source / "prompts" / name, target)
    print(f"들여옴: 코드 {len(FILES)}개, 프롬프트 {len(PROMPTS)}개")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
