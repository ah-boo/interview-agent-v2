"""면접 음성 다루기: ① 전체 음성 보관  ② 발화 구간 나누기.

음성 형식은 PCM16, 모노입니다. (샘플 하나 = 2바이트, 샘플레이트는 .env 의 AUDIO_SAMPLE_RATE)
"""

import math
from array import array
from pathlib import Path

from app.config import settings

# ---------------------------------------------------------------------------
# ① 전체 음성 보관
#    면접 중 들어온 음성을 파일 하나에 이어 붙입니다.  →  AUDIO_DIR/<interview_id>.pcm
#    면접이 끝나면 평가 리포트가 이 파일을 통째로 다시 받아 적습니다.
# ---------------------------------------------------------------------------


def audio_path(interview_id: str) -> Path:
    # 파일 이름에 쓸 수 없는 글자를 빼서, 엉뚱한 경로에 쓰는 일을 막습니다.
    safe_name = "".join(ch for ch in interview_id if ch.isalnum() or ch in "-_")
    if not safe_name:
        raise ValueError("interview_id가 올바르지 않습니다")
    return Path(settings.audio_dir) / f"{safe_name}.pcm"


def save_chunk(interview_id: str, chunk: bytes) -> None:
    path = audio_path(interview_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("ab") as file:  # "ab" = 파일 끝에 이어 쓰기
        file.write(chunk)


def has_audio(interview_id: str) -> bool:
    path = audio_path(interview_id)
    return path.is_file() and path.stat().st_size > 0


def load_all(interview_id: str) -> bytes:
    return audio_path(interview_id).read_bytes()


# ---------------------------------------------------------------------------
# ② 발화 구간 나누기
#    음성이 조각조각 들어오므로 "한 사람이 한 번 말한 구간"으로 잘라야 받아 적을 수 있습니다.
#    소리가 커지면 구간을 시작하고, 일정 시간 조용하면 구간을 끝냅니다.
# ---------------------------------------------------------------------------

FRAME_MS = 20  # 음성을 20ms 단위(프레임)로 잘라서 봅니다


def loudness(frame: bytes) -> float:
    """프레임의 소리 크기(RMS). 값이 클수록 큰 소리입니다."""
    samples = array("h")  # "h" = 16비트 정수
    samples.frombytes(frame[: len(frame) - (len(frame) % 2)])
    if not samples:
        return 0.0
    return math.sqrt(sum(sample * sample for sample in samples) / len(samples))


class Segmenter:
    """들어오는 음성을 발화 구간으로 자릅니다.

    사용법:  segments = segmenter.feed(음성 조각)
            → 끝난 구간이 있으면 [(구간 음성, 시작 ms, 끝 ms), ...] 를 돌려주고, 없으면 빈 목록
    """

    def __init__(self) -> None:
        self.frame_bytes = settings.audio_sample_rate * FRAME_MS // 1000 * 2  # 프레임 하나의 바이트 수
        self.silence_frames = max(1, settings.vad_silence_ms // FRAME_MS)  # 이만큼 조용하면 구간 끝
        self.max_frames = max(1, settings.vad_max_segment_ms // FRAME_MS)  # 구간의 최대 길이

        self.leftover = b""  # 프레임 하나가 안 돼서 남겨 둔 바이트
        self.frames: list[bytes] = []  # 지금 만들고 있는 구간 (비어 있으면 "말하는 중이 아님")
        self.silent_count = 0  # 연속으로 조용했던 프레임 수
        self.frame_index = 0  # 지금까지 본 프레임 수 (시각 계산용)
        self.start_index = 0  # 현재 구간이 시작된 프레임 번호

    def feed(self, chunk: bytes) -> list[tuple[bytes, int, int]]:
        self.leftover += chunk
        finished: list[tuple[bytes, int, int]] = []

        while len(self.leftover) >= self.frame_bytes:
            frame = self.leftover[: self.frame_bytes]
            self.leftover = self.leftover[self.frame_bytes :]
            is_loud = loudness(frame) >= settings.vad_rms_threshold

            if not self.frames:
                # 말하는 중이 아님 → 소리가 나면 새 구간 시작
                if is_loud:
                    self.frames = [frame]
                    self.silent_count = 0
                    self.start_index = self.frame_index
            else:
                # 말하는 중 → 프레임을 쌓다가, 충분히 조용했거나 너무 길어지면 구간을 끝냄
                self.frames.append(frame)
                self.silent_count = 0 if is_loud else self.silent_count + 1
                if self.silent_count >= self.silence_frames or len(self.frames) >= self.max_frames:
                    finished.append(self._close_segment())

            self.frame_index += 1
        return finished

    def flush(self) -> list[tuple[bytes, int, int]]:
        """연결이 끊길 때, 만들고 있던 구간이 있으면 마무리해서 돌려줍니다."""
        return [self._close_segment()] if self.frames else []

    def _close_segment(self) -> tuple[bytes, int, int]:
        pcm = b"".join(self.frames)
        start_ms = self.start_index * FRAME_MS
        end_ms = start_ms + len(self.frames) * FRAME_MS
        self.frames = []
        self.silent_count = 0
        return pcm, start_ms, end_ms
