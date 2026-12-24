"""꼬리 질문 견줄 틀(scripts/eval_followup.py): 면접 방과 같은 자리 · 같은 입력으로 만든다."""

from __future__ import annotations

import eval_followup
from app.blind.filter import BlindFilter
from app.blind.rules import BlindRules
from app.graphs.runner import GraphRunner
from app.providers.registry import build_providers
from app.settings import Settings

DIALOGUE = {
    "questions": [{"id": "EQI1", "category": "개념", "text": "가상 메모리에 대해 설명해 주세요."}],
    "context": {"candidateBrief": "임베디드 펌웨어 3년", "followUp": {"prompt": "수치를 물어 주세요", "count": 1},
                "checkPoints": [{"questionTypeName": "개념", "title": "기초 이해", "detail": "원리를 자기 말로 설명하는지"},
                                {"questionTypeName": "경험", "title": "맡은 범위", "detail": "혼자 한 것과 함께 한 것"}]},
    "utterances": [
        {"speaker": "INTERVIEWER", "text": "가상 메모리에 대해 설명해 주세요", "questionId": "EQI1"},
        {"speaker": "CANDIDATE", "text": "가상 메모리는 프로세스마다 독립된 주소 공간을 주는 방법입니다"},
        {"speaker": "CANDIDATE", "text": "페이지 단위로 실제 메모리에 이어 주고 모자라면 디스크로 내보냅니다"},
        {"speaker": "INTERVIEWER", "text": "네 알겠습니다"},
        {"speaker": "CANDIDATE", "text": "네"},  # 짧은 답: 만들지 않는다
        {"speaker": "INTERVIEWER", "text": "실제로 써 본 적이 있나요"},
        {"speaker": "CANDIDATE", "text": "동아리에서 메모리 부족 문제를 페이지 크기를 바꿔 해결한 적이 있습니다"},
    ],
}


def _graphs(settings: Settings) -> GraphRunner:
    blind = BlindFilter(BlindRules.load(settings.blind.rules_file), settings.blind.mask_text)
    return GraphRunner(build_providers(settings.providers.providers_file), blind)


async def test_makes_followups_where_an_answer_ends():
    settings = Settings()
    seen: list[dict] = []

    def spy(inputs: dict) -> dict:
        seen.append(inputs)
        return inputs

    rows = await eval_followup.run(DIALOGUE, _graphs(settings), settings, variants={"지금": spy, "같은 것": spy})
    assert [r["seq"] for r in rows] == [3, 7]  # 답이 이어지는 2번과 짧은 5번은 건너뛴다
    assert rows[0]["answer"].startswith("가상 메모리는") and rows[0]["answer"].endswith("내보냅니다")
    assert rows[1]["question"] == "실제로 써 본 적이 있나요"
    assert all(set(r["results"]) == {"지금", "같은 것"} and "items" in r["results"]["지금"] for r in rows)
    first = seen[0]  # 면접 방이 만드는 입력 그대로다
    assert [x["seq"] for x in first["qa"]] == [1, 2, 3] and first["candidate_brief"] == "임베디드 펌웨어 3년"
    assert first["asked"][0] == "가상 메모리에 대해 설명해 주세요." and first["admin"]["count"] == 1
    # 지금 질문: 준비된 질문을 물었으면 그 질문과 같은 유형의 확인할 점만, 즉석 질문이면 그 말과 확인할 점 모두
    assert first["current_question"] == "가상 메모리에 대해 설명해 주세요."
    assert [p["title"] for p in first["check_points"]] == ["기초 이해"]
    assert seen[2]["current_question"] == "실제로 써 본 적이 있나요"  # "네 알겠습니다"는 묻는 말이 아니라 넘어간다
    assert [p["title"] for p in seen[2]["check_points"]] == ["기초 이해", "맡은 범위"]
    before = eval_followup.VARIANTS["앞"](dict(first))  # 견줄 앞 판: 둘을 비운 입력
    assert before["current_question"] == "" and before["check_points"] == [] and before["qa"] == first["qa"]
    assert "(없음)" in eval_followup.render([{**rows[0], "results": {"지금": {"items": [], "seconds": 0.1}}}], title="t")


async def test_limit_and_failed_variant():
    settings = Settings()

    def broken(inputs: dict) -> dict:
        return {**inputs, "없는 칸": 1}

    rows = await eval_followup.run(DIALOGUE, _graphs(settings), settings, limit=1, variants={"지금": lambda x: x,
                                                                                               "깨짐": broken})
    assert len(rows) == 1 and rows[0]["results"]["깨짐"]["error"] == "TypeError"
    assert "(실패: TypeError)" in eval_followup.render(rows, title="t")
