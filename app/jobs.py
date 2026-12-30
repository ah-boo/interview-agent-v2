"""오래 걸리는 작업 관리 (평가 리포트용).

평가 리포트는 전체 음성을 다시 받아 적어야 해서 몇 분이 걸릴 수 있습니다.
그래서 요청을 받으면 바로 "접수했다"(job_id)고 답하고, 실제 작업은 뒤에서 돌립니다.
결과는 두 가지 방법으로 받을 수 있습니다.

    ① 조회:  GET /evaluation_report/jobs/{job_id}  를 주기적으로 호출
    ② 콜백:  요청할 때 callback_url 을 주면, 작업이 끝났을 때 그 주소로 결과를 POST

주의: 작업 목록은 이 프로세스의 메모리에만 있습니다. 서버를 다시 띄우면 사라집니다.
"""

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable

import httpx

from app.errors import AgentError
from app.schemas.api import EvaluationReport, JobResponse

logger = logging.getLogger(__name__)

_jobs: dict[str, JobResponse] = {}  # job_id → 작업 상태
_running_tasks: set[asyncio.Task] = set()  # 실행 중인 작업이 중간에 사라지지 않게 잡아 둡니다


def get_job(job_id: str) -> JobResponse | None:
    return _jobs.get(job_id)


def start_job(work: Callable[[], Awaitable[EvaluationReport]], callback_url: str | None) -> JobResponse:
    """작업을 접수하고 뒤에서 실행을 시작합니다. 접수 상태(PENDING)를 바로 돌려줍니다."""
    job = JobResponse(job_id=f"J-{uuid.uuid4().hex[:12]}", status="PENDING")
    _jobs[job.job_id] = job

    task = asyncio.create_task(_run_job(job.job_id, work, callback_url))
    _running_tasks.add(task)
    task.add_done_callback(_running_tasks.discard)
    return job


async def _run_job(job_id: str, work: Callable[[], Awaitable[EvaluationReport]], callback_url: str | None) -> None:
    _jobs[job_id] = JobResponse(job_id=job_id, status="RUNNING")

    try:
        report = await work()
        job = JobResponse(job_id=job_id, status="SUCCEEDED", result=report)
    except AgentError as error:  # 예상한 실패: 오류 코드를 그대로 남깁니다
        job = JobResponse(job_id=job_id, status="FAILED", error_code=error.code, error_message=error.message)
    except Exception as error:  # 예상하지 못한 실패
        logger.exception("작업 실패 (%s)", job_id)
        job = JobResponse(job_id=job_id, status="FAILED", error_code="INTERNAL_ERROR", error_message=str(error))

    _jobs[job_id] = job

    if callback_url:
        await _send_callback(callback_url, job)


async def _send_callback(callback_url: str, job: JobResponse) -> None:
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.post(callback_url, json=job.model_dump(mode="json"))
            response.raise_for_status()
    except httpx.HTTPError as error:
        # 콜백이 실패해도 결과는 남아 있으니 조회(①)로 가져갈 수 있습니다.
        logger.warning("콜백 실패 (%s → %s): %s", job.job_id, callback_url, error)
