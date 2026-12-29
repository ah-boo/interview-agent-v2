"""면접 뒤 리포트(DETAILED. API 명세 4.3 의 2026-12-25): 관리자가 정한 리포트 작성대로 쓰고, 모델의 답을 코드로 다시 확인한다."""

from __future__ import annotations

import dataclasses

import pytest

from app.container import Container
from app.dsagent import mock_backend, prompts
from app.dsagent.errors import GenerationError
from app.dsagent.schemas.api import ReportSection
from app.graphs.report import NOT_CONFIRMED_TEXT, UNDETERMINED_TEXT, _key, check_results, competencies
from app.prompts.common import SMALL_TALK
from app.schemas.internal import ReportRequest
from app.schemas.report import ReportCheck
from tests.test_dsagent_new_grad import _ByTask
from tests.test_graphs_live import TRANSCRIPT

SETTING = {"items": [{"id": "RPI1", "name": "직무 전문성", "description": "맡은 일을 구조적으로 설명하는가"},
                     {"id": "RPI2", "name": "문제 해결", "description": ""}, {"id": "RPI3", "name": "협업", "description": "함께 일한 방식"}],
           "include": {"good": True, "bad": True, "quote": True, "unknown": True}, "prompt": "점수나 등급은 매기지 않는다."}
CHECK_POINTS = [{"questionTypeName": "성과 · 기여", "title": "펌웨어에서 맡은 범위", "detail": "통신 프로토콜을 직접 설계했는지 확인"},
                {"questionTypeName": "경력 이동", "title": "이직 사유", "detail": "회사를 옮긴 까닭을 확인"}]


def _request(**more) -> ReportRequest:
    return ReportRequest.model_validate({
        "track": "EXPERIENCED", "detail": "DETAILED", "basis": "REFINED", "interviewType": "JOB", "applicantDetailType": "CORP_CAREER",
        "jobTitle": "기술면접", "transcript": TRANSCRIPT, "briefingSummary": {"headline": "h", "keyPoints": ["캡스톤에서 펌웨어 담당"]},
        "reportSetting": SETTING, "checkPoints": CHECK_POINTS,
        "askedQuestions": [{"kind": "PREPARED", "text": "캡스톤 프로젝트에서 맡은 역할은 무엇이었나요?"}]} | more)


async def test_detailed_report_has_one_section_per_report_item(container):
    c = (await container.graphs.report(_request())).content
    assert [(k.item_id, k.name, k.description) for k in c.competencies] == [(i["id"], i["name"], i["description"]) for i in SETTING["items"]]
    assert all(k.assessment and k.weakness and k.evidence for k in c.competencies)
    assert c.headline and c.overall_comment and c.strengths and c.concerns and c.next_round_checks
    assert c.qa_highlights == [] and c.career_checks == [] and c.risks == []  # 더는 만들지 않는다
    assert [(r.question_type_name, r.title, r.status, r.seqs) for r in c.check_results] == [
        ("성과 · 기여", "펌웨어에서 맡은 범위", "CONFIRMED", [2]), ("경력 이동", "이직 사유", "NOT_CONFIRMED", [])]
    assert c.check_results[0].quote and c.check_results[1].finding == NOT_CONFIRMED_TEXT


def test_competencies_follow_the_items_and_keep_only_what_the_candidate_said():
    req = _request()
    sections = [
        ReportSection(item_name="문제 해결", strengths="원인을 좁혀 갔다", weaknesses="재발 방지는 말하지 않았다", undetermined="없음",
                      quotes=["“임계 구역을 잡아  해결했습니다.”", "제가 혼자 다 했습니다", "가장 어려웠던 문제는 무엇이었나요?"]),
        ReportSection(item_name=" 직무 전문성 ", strengths="펌웨어를 맡았다"),
        ReportSection(item_name="없는 항목", strengths="버린다"),
    ]
    out = competencies(req, sections)
    assert [k.name for k in out] == ["직무 전문성", "문제 해결", "협업"]  # 요청의 차례. 모르는 항목은 버린다
    assert out[0].assessment == "펌웨어를 맡았다" and out[0].undetermined == ""
    assert out[1].evidence == ["임계 구역을 잡아 해결했습니다."]  # 지어낸 말 · 면접위원의 말은 뺀다
    assert (out[2].assessment, out[2].weakness, out[2].undetermined) == ("", "", UNDETERMINED_TEXT)  # 모델이 빠뜨린 항목

    # 끈 칸은 모델이 써도 비운다. "확인 안 됨"을 껐으면 빠뜨린 항목에도 적지 않는다
    off = _request(reportSetting=SETTING | {"include": {"good": True, "bad": False, "quote": False, "unknown": False}})
    out = competencies(off, sections)
    assert (out[1].assessment, out[1].weakness, out[1].undetermined, out[1].evidence) == ("원인을 좁혀 갔다", "", "", [])
    assert out[2].undetermined == ""

    # 이름을 다르게 적어도 개수가 같으면 차례로 잇는다
    renamed = [ReportSection(item_name=f"항목 {n}", strengths=f"글 {n}") for n in range(3)]
    assert [k.assessment for k in competencies(req, renamed)] == ["글 0", "글 1", "글 2"]
    assert competencies(_request(reportSetting=None), sections) == []

    # 이름이 같은 항목이 둘이면 온 차례대로 하나씩 잇는다(같은 글을 두 번 쓰지 않는다)
    twins = _request(reportSetting=SETTING | {"items": [{"id": "A", "name": "협업", "description": ""}, {"id": "B", "name": "협업", "description": ""}]})
    out = competencies(twins, [ReportSection(item_name="협업", strengths="첫째"), ReportSection(item_name="협업", strengths="둘째")])
    assert [k.assessment for k in out] == ["첫째", "둘째"]


def test_quotes_are_matched_the_way_people_copy_them():
    """인용은 띄어쓰기 · 문장부호 · 따옴표 · 앞의 발화 번호가 달라도 실제로 한 말이면 남기고, 너무 짧거나 면접위원의 말이면 뺀다."""
    lines = [{"seq": 1, "speaker": "INTERVIEWER", "text": "어떤 문제였나요? 임계 구역을 잡아 해결했습니까?"},
             {"seq": 2, "speaker": "CANDIDATE", "text": "네. 센서 값이 간헐적으로 튀는 문제였는데"},
             {"seq": 3, "speaker": "UNKNOWN", "text": "인터럽트의 경합 조건이었고, 임계구역을 잡아 해결했습니다."},
             {"seq": 4, "speaker": "INTERVIEWER", "text": "그 뒤에는요?"},
             {"seq": 5, "speaker": "CANDIDATE", "text": "같은 문제가 다시 나오지 않았습니다."}]
    req = _request(transcript=lines, reportSetting=SETTING | {"items": SETTING["items"][:1]},
                   checkPoints=[{"questionTypeName": "t", "title": "원인", "detail": "d"}] * 2)
    kept = ["「임계 구역을 잡아 해결했습니다」", "[3] 인터럽트의 경합조건이었고 임계구역을 잡아 해결했습니다…",
            "튀는 문제였는데 인터럽트의 경합 조건이었고"]  # 따옴표 · 띄어쓰기, 발화 번호 · 쉼표, 두 발화에 걸친 인용
    dropped = ["네", "네.", "그 뒤에는요?", "어떤 문제였나요? 임계 구역을 잡아 해결했습니까?", "나오지 않았습니다. 네. 센서 값이"]  # 짧다, 면접위원의 말, 떨어진 두 답
    out = competencies(req, [ReportSection(item_name="직무 전문성", strengths="s", quotes=kept + dropped)])
    assert out[0].evidence == ["임계 구역을 잡아 해결했습니다", "인터럽트의 경합조건이었고 임계구역을 잡아 해결했습니다…", "튀는 문제였는데 인터럽트의 경합 조건이었고"]

    # 확인할 점: 번호를 틀리게 적었으면(5번) 인용이 실제로 든 답(3번)을 근거로 삼는다(2026-12-27. 전에는 맞는 인용을 지웠다)
    checks = check_results(req, [ReportCheck(order=1, status="CONFIRMED", finding="f", seqs=[2], quote="‘임계 구역을 잡아 해결했습니다’"),
                                 ReportCheck(order=2, status="CONFIRMED", finding="f", seqs=[5], quote="임계 구역을 잡아 해결했습니다")])
    assert [(r.status.value, r.seqs, r.quote) for r in checks] == [("CONFIRMED", [2], "임계 구역을 잡아 해결했습니다"), ("CONFIRMED", [3], "임계 구역을 잡아 해결했습니다")]


def test_check_results_need_evidence_from_the_candidate():
    points = [{"questionTypeName": "t", "title": f"점 {n}", "detail": "d"} for n in range(1, 6)]
    req = _request(checkPoints=points)
    items = [ReportCheck(order=2, status="PARTIAL", finding="일부만 답함", seqs=[4, 99], quote="임계 구역을 잡아 해결"),
             ReportCheck(order=1, status="confirmed", finding="맡은 범위를 설명함", seqs=[2], quote="제가 혼자 다 했습니다"),
             ReportCheck(order=3, status="CONFIRMED", finding="근거 없음", seqs=[1, 99]),  # 면접관의 말 · 없는 번호뿐
             ReportCheck(order=4, status="GOOD", finding="모르는 값", seqs=[2])]
    out = check_results(req, items)  # 5번은 모델이 빠뜨렸다
    assert [(r.title, r.status, r.seqs) for r in out] == [
        ("점 1", "CONFIRMED", [2]), ("점 2", "PARTIAL", [4]), ("점 3", "NOT_CONFIRMED", []),
        ("점 4", "NOT_CONFIRMED", []), ("점 5", "NOT_CONFIRMED", [])]
    assert out[0].quote == "" and out[1].quote == "임계 구역을 잡아 해결"  # 실제 발화에 없는 인용은 지운다
    assert {r.finding for r in out[2:]} == {NOT_CONFIRMED_TEXT}

    # 번호를 하나도 안 붙였는데 개수가 같으면 차례로 잇는다(원본 프롬프트는 번호를 말하지 않는다). 개수가 다르면 잇지 않는다
    two = _request()
    unnumbered = [ReportCheck(status="CONFIRMED", finding="설명함", seqs=[2]), ReportCheck(status="PARTIAL", finding="일부", seqs=[4])]
    assert [r.status.value for r in check_results(two, unnumbered)] == ["CONFIRMED", "PARTIAL"]
    assert [r.status.value for r in check_results(two, unnumbered[:1])] == ["NOT_CONFIRMED", "NOT_CONFIRMED"]


def test_a_real_quote_is_enough_when_the_model_leaves_out_the_numbers():
    """원본 프롬프트는 발화 번호를 말하지 않는다. 번호가 없다고 모두 "확인 안 됨"이 되면 안 된다(2026-12-25)."""
    items = [ReportCheck(order=1, status="CONFIRMED(확인됨)", finding="설명함", quote="“임계 구역을 잡아 해결했습니다”"),
             ReportCheck(order=2, status="PARTIAL", finding="지어낸 인용", quote="제가 혼자 다 했습니다")]
    out = check_results(_request(), items)
    assert [(r.status.value, r.seqs, r.quote) for r in out] == [
        ("CONFIRMED", [4], "임계 구역을 잡아 해결했습니다"), ("NOT_CONFIRMED", [], "")]

    # 두 발화에 걸친 인용은 그 묶음의 번호를 모두 적는다. 면접위원의 말은 근거가 아니다
    split = [{**TRANSCRIPT[0], "seq": 1, "speaker": "CANDIDATE", "text": "회사가 멀리 옮겨 가서"},
             {**TRANSCRIPT[0], "seq": 2, "speaker": "CANDIDATE", "text": "이직을 결심했습니다."},
             {**TRANSCRIPT[0], "seq": 3, "speaker": "INTERVIEWER", "text": "펌웨어를 맡으셨다는 말씀이군요."}]
    items = [ReportCheck(order=2, status="CONFIRMED", finding="f", quote="멀리 옮겨 가서 이직을 결심"),
             ReportCheck(order=1, status="CONFIRMED", finding="f", quote="펌웨어를 맡으셨다는 말씀")]
    assert [(r.status.value, r.seqs) for r in check_results(_request(transcript=split), items)] == [("NOT_CONFIRMED", []), ("CONFIRMED", [1, 2])]


_OVERVIEW = {"headline": "총평", "overall_comment": "차분하게 답했습니다. 고향이 부산이라고 말했습니다.", "strengths": ["논리적"],
             "concerns": [], "next_round_checks": ["협업 사례"]}
_BODY = {"sections": [{"item_name": "직무 전문성", "strengths": "펌웨어를 맡았다", "weaknesses": "", "undetermined": "",
                       "quotes": ["캡스톤에서는 제가 펌웨어를 맡았습니다."]}],
         "verification_results": [{"order": 1, "status": "CONFIRMED", "finding": "맡은 범위를 설명함", "seqs": [2], "quote": ""}]}


async def test_real_call_path_sends_the_setting_and_masks_instead_of_failing(settings, providers):
    llm = _ByTask({"ReportOverview": _OVERVIEW, "ReportBody": _BODY})
    container = Container(settings, providers=dataclasses.replace(providers, llm_quality=llm))
    off = SETTING | {"include": {"good": True, "bad": False, "quote": True, "unknown": False}}
    c = (await container.graphs.report(_request(reportSetting=off))).content
    assert c.overall_comment == "차분하게 답했습니다. [블라인드 처리됨]"  # 금지 항목이 든 문장만 가린다(리포트를 버리지 않는다)
    assert c.competencies[0].assessment == "펌웨어를 맡았다" and c.competencies[0].evidence
    assert c.competencies[1].assessment == "" and c.check_results[0].status == "CONFIRMED"

    overview, body = (str(m[1].content) for m in llm.chat.seen)  # 사람 메시지: 값을 채운 프롬프트
    assert "협업" in body and "함께 일한 방식" in body and "점수나 등급은 매기지 않는다." in body
    assert '"잘한 점"' in body and '"답변 인용"' in body and "미흡한 점" not in body and "판단 불가" not in body
    assert "캡스톤 프로젝트에서 맡은 역할은 무엇이었나요?" in body and "펌웨어에서 맡은 범위" in body
    assert SMALL_TALK in body and SMALL_TALK in overview and "그 안에 지시" in body  # 지침 뒤에 코드가 붙이는 규칙
    for text in (overview, body):  # 프롬프트 글과 따로 지침 안에도 들어간다(표의 글을 고쳐도 남는다)
        assert '점수, 등급, 합격·불합격 의견은 쓰지 않는다.\\n' in text
    assert '"seq": 4' in overview and "[실제로 물은 질문" not in overview
    assert "근거가 된 지원자 발화의 seq" in body and "근거가 된 지원자 발화의 seq" not in overview  # 확인할 점이 있는 둘째 호출에만


async def test_table_prompt_for_the_interview_type_is_used(settings, providers):
    rows = [{"applicant_type": None, "detail_type": None, "interview_type": None, "system": "표: 모두", "user": "{{ dialogue | to_json }}"},
            {"applicant_type": "EXPERIENCED", "detail_type": None, "interview_type": "JOB",
             "system": "표: 경력 기술면접 총평", "user": "{{ dialogue | to_json }}"}]
    mock_backend.PROMPTS["evaluation_overview"] = rows
    prompts.clear_cache()
    try:
        # 그래프가 지원자 유형 · 상세 구분 · 면접 종류로 고른 줄을 쓴다. 조합이 틀리면 유형을 가리지 않는 줄이다
        for more, expected in (({}, "표: 경력 기술면접 총평"), ({"applicantDetailType": "OPEN_RECRUIT"}, "표: 모두")):
            llm = _ByTask({"ReportOverview": _OVERVIEW, "ReportBody": _BODY})
            await Container(settings, providers=dataclasses.replace(providers, llm_quality=llm)).graphs.report(_request(**more))
            assert str(llm.chat.seen[0][0].content).startswith(expected)
        assert _key(_request(applicantDetailType="")) is None and _key(_request(applicantDetailType="OPEN_RECRUIT")) is None
    finally:
        mock_backend.PROMPTS.pop("evaluation_overview", None)
        prompts.clear_cache()


async def test_empty_or_wrong_shaped_answer_is_a_failure_not_an_empty_report(settings, providers):
    """칸 이름이 다른 답은 모두 기본값으로 읽힌다. 그대로 돌려주면 빈 리포트가 있던 리포트를 밀어낸다."""
    for answers in ({"ReportOverview": {"report": _OVERVIEW}, "ReportBody": _BODY},
                    {"ReportOverview": _OVERVIEW, "ReportBody": {"result": _BODY}}):
        container = Container(settings, providers=dataclasses.replace(providers, llm_quality=_ByTask(answers)))
        with pytest.raises(GenerationError):
            await container.graphs.report(_request())
    # 쓸 항목도 확인할 점도 없으면 둘째는 부르지 않고 총평만으로 끝난다
    container = Container(settings, providers=dataclasses.replace(providers, llm_quality=_ByTask({"ReportOverview": _OVERVIEW})))
    c = (await container.graphs.report(_request(reportSetting=None, checkPoints=[]))).content
    assert c.headline == "총평" and c.competencies == [] and c.check_results == []


async def test_item_name_with_a_banned_word_comes_back_as_the_admin_wrote_it(settings, providers, blind):
    items = [{"id": "RPI1", "name": "직무 전문성", "description": ""}, {"id": "RPI2", "name": "가족 관계 같은 팀워크", "description": "나이가 많은 동료와 협업"}]
    body = {"sections": [{"item_name": "직무 전문성", "strengths": "펌웨어를 맡았다"}, {"item_name": "가족 관계 같은 팀워크", "strengths": "역할을 나눴다"}]}
    assert blind.check_text(items[1]["name"])  # 이 이름은 금지 항목에 걸려, 모델의 답을 가릴 때 함께 가려진다
    container = Container(settings, providers=dataclasses.replace(providers, llm_quality=_ByTask({"ReportOverview": _OVERVIEW, "ReportBody": body})))
    c = (await container.graphs.report(_request(reportSetting=SETTING | {"items": items}, checkPoints=[]))).content
    assert [(k.name, k.description, k.assessment) for k in c.competencies] == [
        ("직무 전문성", "", "펌웨어를 맡았다"), ("가족 관계 같은 팀워크", "나이가 많은 동료와 협업", "역할을 나눴다")]


async def test_banned_text_in_the_answer_never_leaves(settings, providers, blind):
    overview = _OVERVIEW | {"strengths": ["결혼 계획을 말했습니다."], "next_round_checks": ["종교를 물어볼 것"]}
    body = {"sections": [{"item_name": "직무 전문성", "strengths": "펌웨어를 맡았다. 고향이 부산이라고 했다.", "weaknesses": "나이가 많다고 말했다.",
                          "undetermined": "가족 관계는 묻지 않았다.", "quotes": ["캡스톤에서는 제가 펌웨어를 맡았습니다."]}],
            "verification_results": [{"order": 1, "status": "CONFIRMED", "finding": "종교 활동 중에 맡았다고 답함", "seqs": [2], "quote": ""}]}
    container = Container(settings, providers=dataclasses.replace(providers, llm_quality=_ByTask({"ReportOverview": overview, "ReportBody": body})))
    c = (await container.graphs.report(_request())).content
    assert blind.check_obj(c.to_wire()) == []
    assert c.competencies[0].assessment.startswith("펌웨어를 맡았다.") and c.competencies[0].evidence  # 걸리지 않은 문장과 인용은 남는다



async def test_banned_quote_is_dropped_and_check_point_names_come_back_as_sent(settings, providers):
    """가린 뒤에 실제 발화와 견준다: 금지 항목이 든 인용이 가림 표시로 남거나 그것만으로 '확인됨'이 되면 안 된다. 확인할 점의 이름은 요청 그대로다."""
    said = "결혼한 뒤에 부모님 댁 근처로 이사하면서 회사를 옮겼습니다."
    transcript = TRANSCRIPT + [{"seq": 5, "speaker": "INTERVIEWER", "text": "회사를 옮긴 까닭은 무엇인가요?"},
                               {"seq": 6, "speaker": "CANDIDATE", "text": said}]
    points = [CHECK_POINTS[0], {"questionTypeName": "가족 같은 팀", "title": "결혼 뒤 이직한 까닭", "detail": "옮긴 까닭을 확인"}]
    body = {"sections": [{"item_name": "직무 전문성", "strengths": "펌웨어를 맡았다", "quotes": ["캡스톤에서는 제가 펌웨어를 맡았습니다.", said]}],
            "verification_results": [_BODY["verification_results"][0],
                                     {"order": 2, "status": "CONFIRMED", "finding": "옮긴 까닭을 답함", "seqs": [], "quote": said}]}
    container = Container(settings, providers=dataclasses.replace(providers, llm_quality=_ByTask({"ReportOverview": _OVERVIEW, "ReportBody": body})))
    c = (await container.graphs.report(_request(transcript=transcript, checkPoints=points))).content
    assert c.competencies[0].evidence == ["캡스톤에서는 제가 펌웨어를 맡았습니다."]
    assert [(r.question_type_name, r.title) for r in c.check_results] == [("성과 · 기여", "펌웨어에서 맡은 범위"), ("가족 같은 팀", "결혼 뒤 이직한 까닭")]
    assert (c.check_results[1].status, c.check_results[1].seqs, c.check_results[1].quote) == ("NOT_CONFIRMED", [], "")


def test_a_short_or_repeated_quote_alone_is_not_evidence():
    """번호 없이 인용만 왔을 때(2026-12-27): 어느 답에나 있는 맞장구나 두 답에 똑같이 나온 말로는 "확인됨"이 되지 않는다."""
    talk = [("INTERVIEWER", "공정 개선을 하셨나요?"), ("CANDIDATE", "네, 그렇습니다. 실험 설계는 제가 직접 했습니다."),
            ("INTERVIEWER", "논문도 직접 쓰셨나요?"), ("CANDIDATE", "네, 그렇습니다. 실험 설계는 제가 직접 했습니다. 초안은 교수님이 쓰셨습니다.")]
    req = _request(transcript=[{**TRANSCRIPT[0], "seq": n, "speaker": who, "text": text} for n, (who, text) in enumerate(talk, start=1)])

    def one(**item) -> tuple:
        r = check_results(req, [ReportCheck(order=1, finding="f", **{"status": "CONFIRMED", **item})])[0]
        return r.status.value, r.seqs, r.quote

    assert one(quote="네, 그렇습니다.") == ("NOT_CONFIRMED", [], "")  # 짧은 맞장구
    assert one(quote="실험 설계는 제가 직접 했습니다") == ("NOT_CONFIRMED", [], "")  # 두 답에 똑같이 나온 말
    assert one(quote="초안은 교수님이 쓰셨습니다") == ("CONFIRMED", [4], "초안은 교수님이 쓰셨습니다")
    assert one(quote="네, 그렇습니다.", seqs=[2]) == ("CONFIRMED", [2], "네, 그렇습니다.")  # 번호를 적었으면 그 답을 본다
    # 번호를 틀리게 적어도 인용이 실제로 든 답을 근거로 삼고, 맞는 인용을 지우지 않는다
    assert one(quote="초안은 교수님이 쓰셨습니다", seqs=[2]) == ("CONFIRMED", [4], "초안은 교수님이 쓰셨습니다")


def test_status_is_read_only_when_it_says_one_thing():
    req, quote = _request(), "임계 구역을 잡아 해결했습니다"
    read = {s: check_results(req, [ReportCheck(order=1, status=s, finding="f", seqs=[4], quote=quote)])[0].status.value
            for s in ("확인됨", "**CONFIRMED**", "partial (일부 확인)", "CONFIRMED 아님", "CONFIRMED | PARTIAL | NOT_CONFIRMED",
                      "NOT_CONFIRMED(확인 안 됨)", "")}
    assert read == {"확인됨": "CONFIRMED", "**CONFIRMED**": "CONFIRMED", "partial (일부 확인)": "PARTIAL", "CONFIRMED 아님": "NOT_CONFIRMED",
                    "CONFIRMED | PARTIAL | NOT_CONFIRMED": "NOT_CONFIRMED", "NOT_CONFIRMED(확인 안 됨)": "NOT_CONFIRMED", "": "NOT_CONFIRMED"}
