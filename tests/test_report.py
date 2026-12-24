"""면접 뒤 리포트(DETAILED. API 명세 4.3 의 2026-12-25): 관리자가 정한 리포트 작성대로 쓰고, 모델의 답을 코드로 다시 확인한다."""

from __future__ import annotations

import dataclasses

from app.container import Container
from app.dsagent import mock_backend, prompts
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
    assert '"seq": 4' in overview and "[실제로 물은 질문" not in overview


async def test_table_prompt_for_the_interview_type_is_used(container):
    row = {"applicant_type": "EXPERIENCED", "detail_type": None, "interview_type": "JOB",
           "system": "표: 경력 기술면접 총평", "user": "{{ dialogue | to_json }}"}
    mock_backend.PROMPTS["evaluation_overview"] = [row]
    prompts.clear_cache()
    try:
        system, _ = await prompts.render("evaluation_overview", _key(_request()), dialogue=[])
        assert system == "표: 경력 기술면접 총평"
        assert _key(_request(applicantDetailType="")) is None and _key(_request(applicantDetailType="OPEN_RECRUIT")) is None
    finally:
        mock_backend.PROMPTS.pop("evaluation_overview", None)
        prompts.clear_cache()
