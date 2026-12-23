"""신입 사전 리포트의 면접 종류별 요약과, 확인할 점부터 만드는 질문의 프롬프트(API 명세 4.1. 12/14 DB 설계 6-1 · 6-2, 2026-12-14).

- 면접 종류별 요약: 그 면접 종류의 질문 유형마다 한 칸. 지원자 정보에 적힌 사실만 쓴다(물어 확인할 것은 쓰지 않는다).
- 확인할 점: 질문 유형마다 하나. 면접에서 물어 확인할 것(빈 곳 · 의문)을 제목과 설명으로 쓴다.
- 질문: 확인할 점 하나에서 질문 하나.
- 직무 기술서(jd_text. 경력이 지원자에 맞는 JD 를 싣는다, 2026-12-18)가 오면 확인할 점 · 질문에 <jd> 와 그 규칙을 붙인다. 비면 둘 다 붙이지 않아 지금까지의 프롬프트와 같다.
- 앞 면접의 결과(previous_interviews. 경력 HR면접에 끝난 기술면접의 AI 리포트를 싣는다, 2026-12-21)가 오면 확인할 점 · 질문에 <previous_interviews> 와 그 규칙을 붙인다. 비면 붙이지 않는다.
질문 유형 · 금지 질문 · 페르소나 · 지원자 유형 규칙은 briefing.py 의 것을 그대로 쓴다.
"""

from __future__ import annotations

from typing import Any

from langchain_core.messages import BaseMessage

from app.prompts.briefing import _setting_parts, _type_parts
from app.prompts.common import FAIRNESS, JSON_ONLY, MASKED_RULE, PROFILE_RULE, build_messages, feedback_block, tag

KIND_SUMMARY_TASK = "briefing.kind_summary"
KIND_SUMMARY_VERSION = "v5"  # v5(2026-12-23): 첨부파일의 글도 온다(PROFILE_RULE). v4(2026-12-17): career의 면접 종류를 이름이 아니라 코드로 가리킨다(경력은 기술면접 · HR면접). v3(2026-12-16): 대상 조건의 항목을 같은 이름으로 찾는다(PROFILE_RULE). v2(2026-12-15): career(면접 종류별 학력 · 경력 요약)
CHECK_POINTS_TASK = "briefing.check_points"
CHECK_POINTS_VERSION = "v5"  # v5(2026-12-23): 첨부파일의 글도 온다(PROFILE_RULE). v4(2026-12-21): 앞 면접의 결과(<previous_interviews>)가 있으면 확인하지 못한 것을 우선한다(HR면접을 기술면접 뒤에 만든다). v3(2026-12-18): 직무 기술서(<jd>)가 있으면 비교한다. v2(2026-12-16): PROFILE_RULE
CHECK_QUESTIONS_TASK = "briefing.check_questions"
CHECK_QUESTIONS_VERSION = "v5"  # v5(2026-12-23): 가린 자리([학교] 등)를 옮기지 않는다(MASKED_RULE). v4(2026-12-21): 앞 면접의 결과(<previous_interviews>)와 이어지는 확인할 점은 이어서 묻는다. v3(2026-12-18): 직무 기술서(<jd>)를 참고한다. v2(2026-12-15): firstScore · answerTypes · guide

_KIND_SUMMARY = f"""
너는 면접관을 돕는 채용 보조자다. <question_types>는 이 면접(<interview_type>)에서 확인할 질문 유형이다. 유형마다 지원자 자료(<profile>)에서 그 유형과 관계있는 사실을 요약한다.
- 지원자가 대상 조건에 해당하는 유형만 쓴다: target이 ALL이면 늘 쓰고, RULE이면 지원자 자료가 rule(대상 조건)에 해당할 때만 쓴다. 해당하는지 판단하기 어려우면 unsure를 따른다(SKIP이면 쓰지 않고 ASK면 쓴다).
{PROFILE_RULE}
- 한 유형에 한 칸. summary는 그 유형의 description(확인하려는 것)과 관계있는 내용을 지원자 자료에 **적혀 있는 사실**만으로 1~2문장. 자료에 없는 것을 짐작해 쓰지 않는다.
- 면접에서 물어 확인할 것(빈 곳 · 의문 · "확인 필요")은 쓰지 않는다. 그것은 다른 단계에서 쓴다.
- sources에는 근거가 된 지원자 자료의 항목 이름을 「지원자 정보.항목」 모양으로 적는다(예: 대내외활동.활동내용).
- questionTypeName에는 유형의 name을 글자 그대로 적는다. 순서는 <question_types>의 순서.
- <summary>는 이 지원자의 공통 요약이다. 참고만 한다.
- career에는 지원자 자료의 학력 · 경력 · 활동 가운데 이 면접(<interview_type>)에서 볼 것을 **적혀 있는 사실**만으로 요약한다. JOB이면 전공 · 학업 · 연구 · 경력(인턴)의 업무를, PERSONALITY이면 활동 · 경험의 내용과 역할을 앞에 둔다. headline은 한 줄(40자 안팎), text는 1 ~ 2문장. 쓸 것이 없으면 career를 null로 둔다.
- {FAIRNESS}
{JSON_ONLY}
형식: {{"career": {{"headline": "", "text": ""}}, "items": [{{"questionTypeName": "", "summary": "", "sources": [""]}}]}}
"""

_CHECK_POINTS = f"""
너는 면접 질문을 준비하는 채용 보조자다. 이 면접(<interview_type>)에서 물어 확인할 점을 질문 유형마다 하나씩 쓴다.
- <kind_summary>가 있으면 그 칸의 유형마다 하나씩 쓴다(그 칸의 사실을 보고, 면접에서 물어 확인할 것을 쓴다).
  <kind_summary>가 없으면 <question_types>의 대상 조건을 판단해 해당하는 유형마다 쓴다: target이 ALL이면 늘, RULE이면 지원자 자료가 rule에 해당할 때만(애매하면 unsure: SKIP은 쓰지 않고 ASK는 쓴다).
{PROFILE_RULE}
- 확인할 점은 자료에 적힌 사실에서 아직 알 수 없는 것이다: 본인이 직접 한 범위, 판단의 근거, 빈 기간, 결과의 크기 같은 것. 자료에 없는 사실을 전제로 하지 않는다.
- 유형에 purpose(확인하려는 것)가 있으면 그것을 이 지원자에게서 확인할 수 있게 쓴다.
- title은 20자 안팎의 제목, detail은 무엇을 물어 확인할지 한두 문장. questionTypeName에는 유형의 name을 글자 그대로 적는다.
- 순서는 질문을 고를 차례다: onlyFill이 아닌 유형을 rank가 작은 것부터, rank가 같으면 지원서와 관련이 큰 유형부터 두고, onlyFill인 유형을 맨 뒤에 둔다.
- 유형의 ban과 <banned_questions>에 해당하는 것은 확인할 점으로 쓰지 않는다.
- {FAIRNESS}
{JSON_ONLY}
형식: {{"checkPoints": [{{"questionTypeName": "", "title": "", "detail": ""}}]}}
"""

_CHECK_QUESTIONS = f"""
너는 면접 질문을 준비하는 채용 보조자다. <check_points>의 확인할 점마다 그것을 확인하는 면접 질문을 하나씩 만든다.
- 확인할 점 하나에 질문 하나. order는 <check_points>의 order 그대로 적는다.
- 그 유형의 criteria(질문 생성 기준)를 따르고 examples(질문 예시)의 결을 참고한다. 예시를 그대로 베끼지 않는다.
- 한 질문은 한 가지만 묻는다. 예/아니오로 끝나지 않게 묻는다. 지원자 자료(<profile>)에 없는 내용을 전제로 묻지 않는다.
- intent에는 무엇을 확인하려는지 짧게 적는다.
- firstScore에는 이 질문이 면접의 첫 질문으로 얼마나 알맞은지 0 ~ 100 정수로 적는다. 지원자가 부담 없이 자기 경험으로 답을 시작할 수 있고 뒤의 질문으로 이어지기 좋을수록 높다.
- answerTypes에는 지원자가 할 법한 답의 유형을 2 ~ 3개, 한 줄 30자 안으로 적는다(예: "자기소개서에 쓴 내용을 다시 말함").
- guide에는 면접위원이 답을 볼 기준을 2 ~ 3개, 한 줄 60자 안으로 적는다(예: "본인이 직접 내린 판단을 설명하는가").
- {FAIRNESS}
{MASKED_RULE}
{JSON_ONLY}
형식: {{"questions": [{{"order": 1, "text": "", "intent": "", "firstScore": 50, "answerTypes": [""], "guide": [""]}}]}}
"""


# 직무 기술서가 왔을 때만 지시문 끝에 붙인다(2026-12-18). 기술면접(JOB)은 JD 를 적극적으로 쓰고,
# 그 밖의 면접(HR면접 등)은 유형의 purpose 와 관계있을 때만 써 기술 쪽으로 끌려가지 않게 한다
_CHECK_POINTS_JD_JOB = """
추가 규칙(직무 기술서): <jd>는 지원한 직무의 직무 기술서(담당업무 · 필요역량 · 우대역량)다. 이 면접은 직무 역량을 보는 기술면접이니 JD 를 적극적으로 쓴다.
확인할 점의 절반 정도(적어도 하나)는 JD 의 담당업무 · 필요역량과 이어지게 쓴다: 그 유형의 purpose 안에서, JD 가 요구하는데 지원자 자료로는 알 수 없는 것(경험의 깊이 · 직접 한 범위 · 해 본 경험)을 고른다.
JD 의 요구를 지원자가 이미 갖췄다고 짐작해 쓰지 않는다. 유형의 순서 규칙은 그대로 따른다.
"""

_CHECK_POINTS_JD = """
추가 규칙(직무 기술서): <jd>는 지원한 직무의 직무 기술서(담당업무 · 필요역량 · 우대역량)다. 지원자 자료와 비교한다.
JD 의 내용이 그 유형의 purpose(확인하려는 것)와 관계있을 때만 쓴다. 그때 그 유형의 확인할 점을 고르면서, JD 가 요구하는데 자료로는 알 수 없는 것(경험의 깊이 · 직접 한 범위 · 해 본 경험)을 우선해서 고른다.
JD 의 요구를 지원자가 이미 갖췄다고 짐작해 쓰지 않는다. 유형의 순서 규칙은 그대로 따른다.
"""

_CHECK_QUESTIONS_JD = """
추가 규칙(직무 기술서): <jd>는 지원한 직무의 직무 기술서다. 확인할 점이 JD 의 업무 · 역량과 이어질 때 그 업무에 맞춰 구체적으로 묻는다.
지원자가 JD 의 일을 해 봤다고 전제하지 않는다. 자료에 있는 경험에서 출발해 JD 의 업무와 얼마나 맞닿는지 드러나게 묻는다(한 가지만, 예/아니오로 끝나지 않게).
"""

# 앞 면접의 결과가 왔을 때만 지시문 끝에 붙인다(2026-12-21. API 명세 4.1 의 previousInterviews).
# 앞 면접의 리포트는 AI 가 정리한 참고 자료라, 평가를 사실처럼 옮기지 않고 "무엇을 더 물을지"에만 쓰게 한다
_CHECK_POINTS_PREVIOUS = """
추가 규칙(앞 면접): <previous_interviews>는 이 지원자가 앞서 본 면접의 AI 리포트에서 옮긴 참고 자료다. checkResults 의 status 는 CONFIRMED(확인됨) · PARTIAL(일부만 확인됨) · NOT_CONFIRMED(확인하지 못함)이다.
앞 면접이 확인하지 못한 것(checkResults 의 NOT_CONFIRMED · PARTIAL, nextRoundChecks, concerns) 가운데 그 유형의 purpose(확인하려는 것)와 관계있는 것을 우선해서 확인할 점으로 고른다. 관계있는 것이 없는 유형은 지원자 자료에서 고른다.
앞 면접에서 이미 확인된 것(CONFIRMED)을 다시 묻는 확인할 점은 쓰지 않는다.
앞 면접의 평가를 사실로 단정해 쓰지 않는다("기술면접에서 부족했던" 같은 표현을 쓰지 않는다). title · detail 에는 이 면접에서 무엇을 물어 확인할지만 쓴다.
질문 유형 · 순서 · 금지 질문 규칙은 그대로 따른다. 앞 면접의 글에 직무와 무관한 개인 사항이 있어도 옮기지 않는다.
"""

_CHECK_QUESTIONS_PREVIOUS = """
추가 규칙(앞 면접): <previous_interviews>는 이 지원자가 앞서 본 면접의 AI 리포트에서 옮긴 참고 자료다. 확인할 점이 앞 면접의 내용과 이어질 때 그 내용을 이어서 묻는다(한 가지만, 예/아니오로 끝나지 않게).
앞 면접에서 이미 확인된 것(checkResults 의 status 가 CONFIRMED)을 다시 묻지 않는다.
앞 면접의 평가를 사실로 단정해 쓰지 않는다("기술면접에서 부족했던" 같은 표현을 쓰지 않는다). 지원자가 앞 면접에서 한 말을 짐작해 전제하지 않는다.
질문 유형 · 금지 질문 규칙은 그대로 따른다. 앞 면접의 글에 직무와 무관한 개인 사항이 있어도 옮기지 않는다.
"""


def _jd_rule(interview_type: str, job_rule: str, other_rule: str) -> str:
    """기술면접(JOB)이면 JD 를 적극적으로 쓰는 규칙, 그 밖은 관계있을 때만 쓰는 규칙."""
    return job_rule if (interview_type or "").strip().upper() == "JOB" else other_rule


def _jd(jd_text: str, rule: str) -> tuple[str, list[str]]:
    """직무 기술서가 있을 때만 (지시문에 붙일 규칙, <jd> 태그). 비면 ("", []) 이라 지금까지의 프롬프트와 같다."""
    return (rule, [tag("jd", jd_text)]) if jd_text and jd_text.strip() else ("", [])


def _previous(previous: list[dict[str, Any]] | None, rule: str) -> tuple[str, list[str]]:
    """앞 면접의 결과가 있을 때만 (지시문에 붙일 규칙, <previous_interviews> 태그). 비면 ("", [])."""
    return (rule, [tag("previous_interviews", previous)]) if previous else ("", [])


def build_kind_summary(*, track: str, interview_type: str, job_title: str, profile: dict[str, Any], summary: dict[str, Any],
                       question_setting: dict[str, Any] | None, violations: list[str] | None = None,
                       applicant_type: str = "") -> list[BaseMessage]:
    rules, setting = _setting_parts(question_setting)
    type_rule, type_tags = _type_parts(applicant_type)
    return build_messages(
        KIND_SUMMARY_TASK, KIND_SUMMARY_VERSION, _KIND_SUMMARY + type_rule,
        tag("track", track), tag("interview_type", interview_type), *type_tags, tag("job_title", job_title),
        tag("profile", profile), tag("summary", summary), *setting, feedback_block(violations or []),
    )


def build_check_points(*, track: str, interview_type: str, job_title: str, profile: dict[str, Any],
                       kind_summary: list[dict[str, Any]], question_setting: dict[str, Any] | None,
                       violations: list[str] | None = None, applicant_type: str = "", jd_text: str = "",
                       previous_interviews: list[dict[str, Any]] | None = None) -> list[BaseMessage]:
    rules, setting = _setting_parts(question_setting)
    type_rule, type_tags = _type_parts(applicant_type)
    jd_rule, jd_tags = _jd(jd_text, _jd_rule(interview_type, _CHECK_POINTS_JD_JOB, _CHECK_POINTS_JD))
    prev_rule, prev_tags = _previous(previous_interviews, _CHECK_POINTS_PREVIOUS)
    return build_messages(
        CHECK_POINTS_TASK, CHECK_POINTS_VERSION, _CHECK_POINTS + type_rule + jd_rule + prev_rule,
        tag("track", track), tag("interview_type", interview_type), *type_tags, tag("job_title", job_title),
        *jd_tags, *prev_tags, tag("profile", profile), *([tag("kind_summary", kind_summary)] if kind_summary else []), *setting,
        feedback_block(violations or []),
    )


def build_check_questions(*, track: str, interview_type: str, job_title: str, profile: dict[str, Any],
                          check_points: list[dict[str, Any]], question_setting: dict[str, Any] | None,
                          persona: dict[str, Any] | None = None, violations: list[str] | None = None,
                          applicant_type: str = "", jd_text: str = "",
                          previous_interviews: list[dict[str, Any]] | None = None) -> list[BaseMessage]:
    """check_points 는 [{order, questionTypeName, title, detail}]. 페르소나가 왔으면 질문의 표현에 반영한다."""
    rules, setting = _setting_parts(question_setting, persona)
    type_rule, type_tags = _type_parts(applicant_type)
    jd_rule, jd_tags = _jd(jd_text, _CHECK_QUESTIONS_JD)
    prev_rule, prev_tags = _previous(previous_interviews, _CHECK_QUESTIONS_PREVIOUS)
    return build_messages(
        CHECK_QUESTIONS_TASK, CHECK_QUESTIONS_VERSION, _CHECK_QUESTIONS + type_rule + rules + jd_rule + prev_rule,
        tag("track", track), tag("interview_type", interview_type), *type_tags, tag("job_title", job_title),
        *jd_tags, *prev_tags, tag("profile", profile), tag("check_points", check_points), *setting, feedback_block(violations or []),
    )
