"""사전 리포트(브리핑) 프롬프트: 요약, JD 기반 질문, 이력서 기반 질문."""

from __future__ import annotations

from typing import Any

from langchain_core.messages import BaseMessage

from app.prompts.common import FAIRNESS, JSON_ONLY, MASKED_RULE, PROFILE_RULE, build_messages, feedback_block, persona_parts, tag

SUMMARY_TASK = "briefing.summary"
# v2 · JD v5 · RESUME v5 · MORE v4: 지원자의 유형(applicant_type)이 오면 참고 정보로 싣는다(없으면 지시문과 자료가 앞 판과 같다)
SUMMARY_VERSION = "v3"  # v3(2026-12-23): 가린 자리([학교] 등)를 옮기지 않는다(MASKED_RULE. 아래 판도 모두 같이 올렸다)
JD_TASK = "briefing.jd_questions"
JD_VERSION = "v8"  # v8(2026-12-23): 첨부파일의 글도 온다(PROFILE_RULE. RESUME v7 · MORE v6 도 같다). v7: 대상 조건의 항목을 지원자 자료에서 같은 이름으로 찾는다(PROFILE_RULE. 2026-12-16. RESUME v6 · MORE v5 도 같다). v6: 질문 은행(<question_bank>, source BANK)을 뺐다(2026-12-15). v4: 질문 유형의 대상 조건이 글 한 덩이(target · rule · unsure)
RESUME_TASK = "briefing.resume_questions"
RESUME_VERSION = "v7"
MORE_TASK = "briefing.more_questions"
MORE_VERSION = "v6"
FOLLOW_UPS_TASK = "briefing.follow_ups"
FOLLOW_UPS_VERSION = "v2"
FOLLOW_UPS_AGAIN_TASK = "briefing.follow_ups_again"  # 2026-12-09: 고른 예상 꼬리질문만 다시 만든다
FOLLOW_UPS_AGAIN_VERSION = "v2"
RESTYLE_TASK = "briefing.restyle"  # 2026-12-15: 만든 질문의 말투만 페르소나에 맞게 바꾼다(API 명세 4.1.2)
RESTYLE_VERSION = "v1"

_SUMMARY = f"""
너는 면접관을 돕는 채용 보조자다. 지원자 자료와 직무 기술서(JD)를 읽고, 면접관이 면접 직전에 1분 안에 읽을 요약을 쓴다.
- 면접관의 눈으로 쓴다: 무엇을 했는지, JD와 어디가 맞닿는지, 면접에서 확인해야 할 점이 무엇인지.
- 자료에 없는 사실을 지어내지 않는다. 확인이 안 되는 것은 checkPoints에 "확인 필요"로 적는다.
- {FAIRNESS}
{MASKED_RULE}
- headline은 한 문장, keyPoints 3~5개, strengths 2~4개, checkPoints 2~4개, timeline은 시기가 드러난 활동만.
{JSON_ONLY}
형식: {{"headline": "", "keyPoints": [""], "strengths": [""], "checkPoints": [""], "timeline": [{{"period": "", "text": ""}}]}}
"""

_JD = f"""
너는 면접 질문을 준비하는 채용 보조자다. 직무 기술서(JD)에서 이 직무에 꼭 필요한 역량을 뽑아, 그것을 확인하는 질문을 만든다.
- 질문 수는 <count>에 적힌 만큼. 한 질문은 한 가지만 묻는다. 예/아니오로 끝나지 않게 묻는다.
- <track>이 NEW_GRAD면 기초와 학습 태도 위주, EXPERIENCED면 실제 경험과 판단 근거 위주로 묻는다.
- {FAIRNESS}
{JSON_ONLY}
형식: {{"questions": [{{"source": "JD", "category": "", "text": "", "intent": ""}}]}}
"""

_RESUME = f"""
너는 면접 질문을 준비하는 채용 보조자다. 지원자 자료(학력·과목·자기소개서·프로젝트·경력)를 읽고, 본인이 직접 한 일과 깊이를 확인하는 질문을 만든다.
- 질문 수는 <count>에 적힌 만큼. 자료의 구체적인 내용(프로젝트 이름, 맡은 역할, 수치)을 짚어서 묻는다.
- 자료에 없는 내용을 전제로 묻지 않는다. intent에는 무엇을 확인하려는지 짧게 적는다.
- {FAIRNESS}
{JSON_ONLY}
형식: {{"questions": [{{"source": "RESUME", "category": "", "text": "", "intent": ""}}]}}
"""

_MORE = f"""
너는 면접 질문을 준비하는 채용 보조자다. 앞에서 만든 질문이 필요한 수보다 모자라서 <count>에 적힌 만큼만 더 만든다.
- <existing_questions>에 있는 질문과 같은 것을 묻지 않는다. 한 질문은 한 가지만 묻는다. 예/아니오로 끝나지 않게 묻는다.
- 지원자 자료(<profile>)와 직무 기술서(<jd>)에 있는 내용으로 묻는다. 자료가 적으면 <job_title> 직무의 지원자 누구에게나 물을 수 있는 질문을 만든다.
- 자료에 없는 내용을 전제로 묻지 않는다. intent에는 무엇을 확인하려는지 짧게 적는다.
- {FAIRNESS}
{JSON_ONLY}
형식: {{"questions": [{{"source": "RESUME", "category": "", "text": "", "intent": ""}}]}}
"""


# 에이전트 관리에서 정한 질문 유형이 왔을 때만 지시문 끝에 붙인다(API 명세 4.1의 questionSetting)
_TYPES_RULE = f"""
추가 규칙(질문 유형):
- <question_types>는 관리자가 정한 질문 유형이다. rank가 작은 유형부터 먼저 채운다(rank가 없으면 앞에 있는 유형부터). 질문 수가 모자라면 뒤 유형은 건너뛴다.
  rank가 같은 유형끼리는 우선순위가 같다: 그 안에서는 지원서와 관련이 큰 유형부터 고르고, 한 영역에 질문이 몰리지 않게 나눈다.
  onlyFill이 true인 유형은 다른 유형으로 질문 수를 채우지 못할 때만 쓴다. purpose는 그 유형으로 확인하려는 것이다.
- 질문마다 어느 유형의 질문인지 정하고 category에 그 유형의 name을 글자 그대로 적는다. 유형에 맞지 않는 질문은 만들지 않는다.
- 유형의 criteria(질문 생성 기준)를 따르고 examples(질문 예시)의 결을 참고한다. 예시를 그대로 베끼지 않는다.
- 유형의 target이 RULE이면 지원자 자료가 rule(대상 조건)에 해당할 때만 그 유형의 질문을 만든다.
  해당하는지 판단하기 어려우면 unsure를 따른다: SKIP이면 만들지 않고 ASK면 만든다. target이 ALL이면 모든 지원자에게 만든다.
{PROFILE_RULE}
- 유형의 ban에 해당하는 질문은 만들지 않는다.
"""
_BAN_RULE = """
추가 규칙(금지 질문): <banned_questions>에 해당하는 질문은 어떤 유형에서도 만들지 않는다.
"""


# 이 면접에 적용할 페르소나가 왔을 때만 지시문 끝에 붙인다(API 명세 4.1의 persona)
_PERSONA_RULE = """
추가 규칙(페르소나):
- <persona>는 이 면접의 면접위원이 고른 질문 방식이다. 질문의 표현과 묻는 각도를 여기에 맞춘다: interviewStyle의 지시대로 묻는다.
- questionLength가 있으면 질문 길이를 맞춘다: SHORT는 한 문장, MEDIUM은 두 문장 안팎, LONG은 상황 설명을 붙여 세 문장 안팎.
- 무엇을 확인할지(질문 유형, 지원자 자료, 직무 기술서)는 그대로 둔다. 페르소나는 묻는 방식만 바꾼다.
- guard에 적힌 선을 넘지 않는다. 페르소나의 이름이나 "페르소나"라는 말을 질문에 적지 않는다.
"""
_FOLLOW_UPS = f"""
너는 면접 질문을 준비하는 채용 보조자다. <questions>의 질문마다, 지원자가 답한 뒤에 이어서 물을 예상 꼬리질문을 <count>에 적힌 수만큼 미리 만든다.
- 꼬리질문은 그 질문의 답에서 더 확인할 것을 묻는다: 본인이 직접 한 일, 판단의 근거, 구체적인 수치와 결과, 어려웠던 점과 해결.
- 같은 질문의 꼬리질문끼리 서로 다른 것을 묻는다. 원래 질문을 되풀이하지 않는다. 한 꼬리질문은 한 가지만 묻는다.
- 지원자의 답을 아직 모르므로 특정한 답을 전제로 묻지 않는다. 지원자 자료(<profile>)에 없는 내용을 전제로 묻지 않는다.
- {FAIRNESS}
{MASKED_RULE}
{JSON_ONLY}
형식: {{"items": [{{"order": 1, "followUps": [""]}}]}}  (order는 <questions>의 order 그대로)
"""
_FOLLOW_UPS_AGAIN = f"""
너는 면접 질문을 준비하는 채용 보조자다. <questions>의 질문마다, 지원자가 답한 뒤에 이어서 물을 예상 꼬리질문을 그 질문의 count 수만큼 새로 만든다.
- 그 질문의 keep에 있는 꼬리질문은 그대로 쓴다. 그것과 같은 것을 묻지 않는다. 앞에 만들었던 것을 바꾸는 것이므로 새로운 각도로 묻는다.
- 꼬리질문은 그 질문의 답에서 더 확인할 것을 묻는다: 본인이 직접 한 일, 판단의 근거, 구체적인 수치와 결과, 어려웠던 점과 해결.
- 같은 질문의 꼬리질문끼리 서로 다른 것을 묻는다. 원래 질문을 되풀이하지 않는다. 한 꼬리질문은 한 가지만 묻는다.
- 지원자의 답을 아직 모르므로 특정한 답을 전제로 묻지 않는다. 지원자 자료(<profile>)에 없는 내용을 전제로 묻지 않는다.
- {FAIRNESS}
{MASKED_RULE}
{JSON_ONLY}
형식: {{"items": [{{"order": 1, "followUps": [""]}}]}}  (order는 <questions>의 order 그대로)
"""
_FOLLOW_UPS_PERSONA_RULE = """
추가 규칙(페르소나): <persona>는 이 면접의 면접위원이 고른 질문 방식이다. 꼬리질문을 followUpGuide의 경우별 방식과 interviewStyle의 지시대로 묻는다. guard에 적힌 선을 넘지 않는다. 페르소나의 이름을 적지 않는다.
"""


def _persona_parts(persona: dict[str, Any] | None, rule: str = _PERSONA_RULE) -> tuple[str, list[str]]:
    """페르소나가 왔으면 (지시문에 붙일 글, 자료 태그). 빈 값만 있으면 없는 것으로 본다."""
    return persona_parts(persona, rule)


# 지원자의 유형이 왔을 때만 지시문 끝에 붙인다(API 명세 4.1의 applicantType · applicantTypeName).
# 유형마다 다른 규칙은 여기에 두지 않는다: 유형은 백엔드의 고정 목록이고(2026-12-15 코드 관리를 없앴다), 유형별 차이는 그 유형의 에이전트가 가진 질문 유형(questionSetting)으로 온다.
_TYPE_RULE = """
추가 규칙(지원자 유형): <applicant_type>은 이 지원자의 채용 유형이다(예: 공채, 일반 경력). 눈높이를 정하는 참고 정보로만 쓴다.
유형만으로 지원자를 판단하지 않고, 지원자 자료에 없는 경력이나 학위를 유형에서 짐작해 전제로 삼지 않는다.
"""


def _type_parts(applicant_type: str) -> tuple[str, list[str]]:
    """지원자의 유형이 왔으면 (지시문에 붙일 글, 자료 태그). 빈 글이면 없는 것으로 본다."""
    label = (applicant_type or "").strip()
    return (_TYPE_RULE, [tag("applicant_type", label)]) if label else ("", [])


def _setting_parts(question_setting: dict[str, Any] | None, persona: dict[str, Any] | None = None) -> tuple[str, list[str]]:
    """질문 유형 · 금지 질문 · 페르소나가 왔으면 (지시문에 붙일 글, 자료 태그들). 없으면 빈 값. 대체 질문(fallback)은 모델에 주지 않는다."""
    persona_rule, persona_tags = _persona_parts(persona)
    if not question_setting:
        return persona_rule, persona_tags
    rules, parts = "", []
    types = [{k: v for k, v in t.items() if k != "fallback" and v not in ("", [], None)}
             for t in question_setting.get("types") or []]
    if types:
        rules += _TYPES_RULE
        parts.append(tag("question_types", types))
    if (question_setting.get("ban") or "").strip():
        rules += _BAN_RULE
        parts.append(tag("banned_questions", question_setting["ban"]))
    return rules + persona_rule, parts + persona_tags


def build_summary(*, track: str, interview_type: str, job_title: str, jd_text: str, profile: dict[str, Any],
                  violations: list[str] | None = None, applicant_type: str = "") -> list[BaseMessage]:
    type_rule, type_tags = _type_parts(applicant_type)
    return build_messages(
        SUMMARY_TASK, SUMMARY_VERSION, _SUMMARY + type_rule,
        tag("track", track), tag("interview_type", interview_type), *type_tags, tag("job_title", job_title),
        tag("jd", jd_text), tag("profile", profile), feedback_block(violations or []),
    )


def build_jd_questions(*, track: str, interview_type: str, job_title: str, jd_text: str,
                       count: int,
                       violations: list[str] | None = None,
                       question_setting: dict[str, Any] | None = None,
                      persona: dict[str, Any] | None = None, applicant_type: str = "") -> list[BaseMessage]:
    rules, setting = _setting_parts(question_setting, persona)
    type_rule, type_tags = _type_parts(applicant_type)
    return build_messages(
        JD_TASK, JD_VERSION, _JD + type_rule + rules,
        tag("track", track), tag("interview_type", interview_type), *type_tags, tag("job_title", job_title),
        tag("jd", jd_text), tag("count", str(count)), *setting,
        feedback_block(violations or []),
    )


def build_resume_questions(*, track: str, interview_type: str, job_title: str, profile: dict[str, Any],
                           summary: dict[str, Any], count: int,
                           violations: list[str] | None = None,
                           question_setting: dict[str, Any] | None = None,
                      persona: dict[str, Any] | None = None, applicant_type: str = "") -> list[BaseMessage]:
    rules, setting = _setting_parts(question_setting, persona)
    type_rule, type_tags = _type_parts(applicant_type)
    return build_messages(
        RESUME_TASK, RESUME_VERSION, _RESUME + type_rule + rules,
        tag("track", track), tag("interview_type", interview_type), *type_tags, tag("job_title", job_title),
        tag("profile", profile), tag("summary", summary), tag("count", str(count)), *setting,
        feedback_block(violations or []),
    )


def build_more_questions(*, track: str, interview_type: str, job_title: str, jd_text: str, profile: dict[str, Any],
                         existing: list[str], count: int,
                         question_setting: dict[str, Any] | None = None,
                      persona: dict[str, Any] | None = None, applicant_type: str = "") -> list[BaseMessage]:
    """모자란 수만큼 질문을 더 만든다. 질문 유형이 왔으면 앞(우선순위가 높은) 유형부터 채우게 같은 규칙을 붙인다."""
    rules, setting = _setting_parts(question_setting, persona)
    type_rule, type_tags = _type_parts(applicant_type)
    return build_messages(
        MORE_TASK, MORE_VERSION, _MORE + type_rule + rules,
        tag("track", track), tag("interview_type", interview_type), *type_tags, tag("job_title", job_title),
        tag("jd", jd_text), tag("profile", profile), tag("existing_questions", existing), tag("count", str(count)), *setting,
    )


def build_follow_ups(*, track: str, interview_type: str, job_title: str, profile: dict[str, Any],
                     questions: list[dict[str, Any]], count: int,
                     persona: dict[str, Any] | None = None) -> list[BaseMessage]:
    """다 정해진 질문 목록에 예상 꼬리질문을 붙인다. questions 는 [{order, text, intent}]. 페르소나가 왔으면 꼬리질문의 방식에 반영한다."""
    rule, persona_tags = _persona_parts(persona, _FOLLOW_UPS_PERSONA_RULE)
    return build_messages(
        FOLLOW_UPS_TASK, FOLLOW_UPS_VERSION, _FOLLOW_UPS + rule,
        tag("track", track), tag("interview_type", interview_type), tag("job_title", job_title),
        tag("profile", profile), tag("questions", questions), tag("count", str(count)), *persona_tags,
    )


def build_follow_ups_again(*, track: str, interview_type: str, job_title: str, profile: dict[str, Any],
                           questions: list[dict[str, Any]], persona: dict[str, Any] | None = None) -> list[BaseMessage]:
    """고른 예상 꼬리질문만 다시 만든다. questions 는 [{order, text, intent, keep, count}]. 페르소나가 왔으면 꼬리질문의 방식에 반영한다."""
    rule, persona_tags = _persona_parts(persona, _FOLLOW_UPS_PERSONA_RULE)
    return build_messages(
        FOLLOW_UPS_AGAIN_TASK, FOLLOW_UPS_AGAIN_VERSION, _FOLLOW_UPS_AGAIN + rule,
        tag("track", track), tag("interview_type", interview_type), tag("job_title", job_title),
        tag("profile", profile), tag("questions", questions), *persona_tags,
    )


_RESTYLE = f"""
너는 면접 질문을 다듬는 채용 보조자다. <questions>의 질문과 예상 꼬리질문(followUps)을 <persona>의 질문 방식으로 **말투만** 바꿔 쓴다.
- 묻는 내용 · 주제 · 질문 유형은 그대로 둔다. 새 내용을 더하거나 빼지 않는다. 한 질문은 한 가지만 묻는 것도 그대로다.
- interviewStyle 의 지시대로 묻는 방식을, questionLength(SHORT · MEDIUM · LONG)대로 길이를 맞춘다. 꼬리질문은 followUpGuide 를 따른다. guard 에 적힌 선을 넘지 않는다.
- 질문 수와 순서, 질문마다 꼬리질문 수를 그대로 둔다. 페르소나의 이름을 적지 않는다.
- {FAIRNESS}
{JSON_ONLY}
형식: {{"items": [{{"order": 1, "text": "", "followUps": [""]}}]}}  (order는 <questions>의 order 그대로, followUps 는 그 질문의 followUps 와 같은 수)
"""


def build_restyle(*, track: str, interview_type: str, questions: list[dict[str, Any]],
                  persona: dict[str, Any]) -> list[BaseMessage]:
    """만든 질문의 말투만 바꾼다. questions 는 [{order, text, followUps}]."""
    return build_messages(
        RESTYLE_TASK, RESTYLE_VERSION, _RESTYLE,
        tag("track", track), tag("interview_type", interview_type), tag("questions", questions), tag("persona", persona),
    )
