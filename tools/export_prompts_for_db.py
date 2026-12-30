"""prompts/ 폴더의 기본 프롬프트를 DB에 넣을 수 있는 모양으로 정리합니다.

    실행:  python tools/export_prompts_for_db.py            (결과: ./prompt_seed/ 폴더)
           python tools/export_prompts_for_db.py 출력폴더

만드는 파일
    dsinterview_prompts_seed.json          DB 등록용 데이터. 프롬프트 한 건이 한 행입니다.
    DSInterview 프롬프트 DB 등록 목록.md     사람이 읽고 검토하는 목록 (내용은 JSON과 같습니다)

한 행의 항목 (백엔드의 15번 프롬프트 조회 API가 돌려주는 모양 + task)
    task             작업 이름. 조회할 때  GET /prompts/{task}  의 {task}
    applicant_type   이 프롬프트를 쓸 지원자 유형. null 이면 모든 지원자 유형
    detail_type      이 프롬프트를 쓸 상세 유형.   null 이면 모든 상세 유형
    interview_type   이 프롬프트를 쓸 면접 유형.   null 이면 모든 면접 유형
    system           system 메시지 (역할과 규칙)
    user             user 메시지 (실제 데이터가 들어가는 부분)

폴더 위치와 유형 칸의 관계 (app/prompts.py 의 "고르는 규칙"과 같습니다)
    prompts/<작업>/default.md                               → 셋 다 null (기본 프롬프트)
    prompts/<작업>/<지원자 유형>/default.md                  → 지원자 유형만
    prompts/<작업>/<지원자 유형>/<면접 유형>.md              → 지원자 유형 + 면접 유형
    prompts/<작업>/<지원자 유형>/<상세 유형>/<면접 유형>.md   → 셋 다
"""

import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PROMPT_DIR = PROJECT_ROOT / "prompts"
USER_DELIMITER = "===USER==="

# 작업 이름 → (쓰이는 곳, 쓸 수 있는 변수). 목록 문서에 함께 적습니다.
TASK_INFO = {
    "key_career": ("사전 리포트: 핵심 이력", "applicant, jd(인성면접이면 비어 있음)"),
    "verification": ("사전 리포트: 검증해야 할 내용", "applicant, rules"),
    "question": ("사전 질문", "applicant, rules, setting, jd"),
    "question_regenerate": ("질문 한 건 재생성", "applicant, rules, setting, jd, existing_questions(기존 질문 전체), target(교체할 질문)"),
    "follow_up_regenerate": ("꼬리질문 한 건 재생성", "applicant, jd, question(질문 문장), follow_ups(기존 꼬리질문 문장들), target(교체할 꼬리질문 문장)"),
    "first_question_index": ("첫 질문 지수 (경력): 사전 질문, 질문 재생성", "questions(order, question_type_code, question)"),
    "persona_question": ("페르소나별 버전 (사전 질문, 재생성, 페르소나 적용)", "persona, questions(question_id, question, follow_ups), interview_type(PERSONALITY 또는 JOB)"),
    "live_refine": ("실시간: 문장 다듬기·화자 나누기 (경력)", "raw_text, role_hint, recent"),
    "live_detect": ("실시간: 질문 감지 (경력)", "utterance, candidates"),
    "live_followup": ("실시간: 꼬리질문 추천 (경력)", "current_question, answer, verification_items, guideline, persona"),
    "report_diarize": ("평가 리포트: 화자 다시 나누기 (경력)", "transcript, speaker_fixes, asked_questions"),
    "evaluation_report": ("평가 리포트: 리포트 작성 (경력)", "dialogue, guideline, pre_report, asked_questions"),
}

TYPE_NAMES = {
    "NEW_GRAD": "신입",
    "EXPERIENCED": "경력",
    "PERSONALITY": "인성면접",
    "JOB": "직무면접",
    "OPEN_RECRUIT": "공채",
    "INTERN": "인턴",
    "SCHOLARSHIP": "장학생",
    "NEW_PHD": "신입박사",
    "CORP_CAREER": "기업경력",
    "CORP_CAREER_PHD": "기업경력+박사",
    "CORP_CAREER_MASTER": "기업경력+석사",
}


def read_row(path: Path) -> dict:
    """프롬프트 파일 하나를 DB 한 행으로 바꿉니다."""
    parts = path.relative_to(PROMPT_DIR).with_suffix("").parts  # 예: ("key_career", "EXPERIENCED", "JOB")
    task, rest = parts[0], parts[1:]

    applicant_type = detail_type = interview_type = None
    if len(rest) == 1 and rest[0] != "default":
        raise ValueError(f"알 수 없는 위치의 프롬프트 파일입니다: {path}")
    if len(rest) == 2:  # <지원자 유형>/<면접 유형>.md 또는 <지원자 유형>/default.md
        applicant_type = rest[0]
        interview_type = None if rest[1] == "default" else rest[1]
    if len(rest) == 3:  # <지원자 유형>/<상세 유형>/<면접 유형>.md
        applicant_type, detail_type, interview_type = rest

    text = path.read_text(encoding="utf-8")
    if USER_DELIMITER not in text:
        raise ValueError(f"{path}: '{USER_DELIMITER}' 구분 줄이 없습니다")
    system, user = text.split(USER_DELIMITER, 1)

    return {
        "task": task,
        "applicant_type": applicant_type,
        "detail_type": detail_type,
        "interview_type": interview_type,
        "system": system.strip(),
        "user": user.strip(),
    }


def scope_text(row: dict) -> str:
    """이 프롬프트가 적용되는 범위를 한글로 적습니다."""
    if row["applicant_type"] is None:
        return "기본 (모든 조합)"
    names = [TYPE_NAMES[row["applicant_type"]]]
    names.append(TYPE_NAMES[row["detail_type"]] if row["detail_type"] else "모든 상세 유형")
    names.append(TYPE_NAMES[row["interview_type"]] if row["interview_type"] else "모든 면접 유형")
    return " · ".join(names)


def code_or_null(value: str | None) -> str:
    return f"`{value}`" if value else "null"


def build_markdown(rows: list[dict]) -> str:
    lines = [
        "# DSInterview 프롬프트 DB 등록 목록",
        "",
        f"DB에 등록할 프롬프트는 {len(rows)}건입니다. 에이전트 서버에 함께 배포되는 기본 프롬프트(`prompts/` 폴더)와 내용이 같고, "
        "등록용 데이터는 `dsinterview_prompts_seed.json` 에 같은 순서로 들어 있습니다.",
        "",
        "## 등록할 때 지킬 것",
        "",
        "- `system` 과 `user` 는 글자 그대로 저장합니다. `{{ applicant | to_json }}` 같은 부분은 에이전트 서버가 값을 채우는 자리이므로 바꾸거나 지우지 않습니다.",
        "- 줄바꿈을 그대로 보존합니다. 길이가 길므로 긴 글 타입(예: CLOB)이 필요합니다.",
        "- 유형 칸(`applicant_type`, `detail_type`, `interview_type`)이 `null` 이면 '모든 값에 적용'입니다. 빈 문자열이 아니라 `null` 로 저장합니다.",
        "- 같은 작업에 같은 유형 조합의 프롬프트는 하나만 둡니다. (작업 + 유형 세 칸이 유일 키)",
        "- 이 목록을 등록하지 않아도 에이전트 서버는 파일의 기본 프롬프트로 동작합니다. 운영 중에 고칠 프롬프트만 등록해도 됩니다.",
        "",
        "## 한 행의 항목",
        "",
        "| 항목 | 설명 |",
        "| --- | --- |",
        "| `task` | 작업 이름. 조회 API `GET /prompts/{task}` 의 `{task}` |",
        "| `applicant_type` | 이 프롬프트를 쓸 지원자 유형. `null` 이면 모든 지원자 유형 |",
        "| `detail_type` | 이 프롬프트를 쓸 상세 유형. `null` 이면 모든 상세 유형 |",
        "| `interview_type` | 이 프롬프트를 쓸 면접 유형. `null` 이면 모든 면접 유형 |",
        "| `system` | system 메시지 (역할과 규칙) |",
        "| `user` | user 메시지 (실제 데이터가 들어가는 부분) |",
        "",
        "## 전체 목록",
        "",
        "| # | task | applicant_type | detail_type | interview_type | 적용 범위 | 쓰이는 곳 |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for number, row in enumerate(rows, start=1):
        used_for, _ = TASK_INFO[row["task"]]
        lines.append(
            f"| {number} | `{row['task']}` | {code_or_null(row['applicant_type'])} | {code_or_null(row['detail_type'])} "
            f"| {code_or_null(row['interview_type'])} | {scope_text(row)} | {used_for} |"
        )

    lines += ["", "## 프롬프트 본문", ""]
    for number, row in enumerate(rows, start=1):
        used_for, variables = TASK_INFO[row["task"]]
        lines += [
            f"### {number}. `{row['task']}` ({scope_text(row)})",
            "",
            f"- 쓰이는 곳: {used_for}",
            f"- 유형 칸: applicant_type={row['applicant_type'] or 'null'}, detail_type={row['detail_type'] or 'null'}, "
            f"interview_type={row['interview_type'] or 'null'}",
            f"- 쓸 수 있는 변수: {variables}",
            "",
            "**system**",
            "",
            "```text",
            row["system"],
            "```",
            "",
            "**user**",
            "",
            "```text",
            row["user"],
            "```",
            "",
        ]
    return "\n".join(lines)


def main() -> None:
    output_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else PROJECT_ROOT / "prompt_seed"
    output_dir.mkdir(parents=True, exist_ok=True)

    rows = [read_row(path) for path in sorted(PROMPT_DIR.rglob("*.md"))]
    # 작업은 TASK_INFO 에 적은 순서로, 같은 작업 안에서는 기본 프롬프트가 먼저 오게 정렬합니다.
    task_order = list(TASK_INFO)
    rows.sort(
        key=lambda row: (
            task_order.index(row["task"]),
            row["applicant_type"] or "",
            row["detail_type"] or "",
            row["interview_type"] or "",
        )
    )

    json_path = output_dir / "dsinterview_prompts_seed.json"
    json_path.write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    markdown_path = output_dir / "DSInterview 프롬프트 DB 등록 목록.md"
    # utf-8-sig: 윈도우 메모장에서 한글이 깨지지 않게 파일 앞에 표시(BOM)를 붙입니다.
    markdown_path.write_text(build_markdown(rows), encoding="utf-8-sig")

    print(f"프롬프트 {len(rows)}건을 정리했습니다.")
    print(f"  {json_path}")
    print(f"  {markdown_path}")


if __name__ == "__main__":
    main()
