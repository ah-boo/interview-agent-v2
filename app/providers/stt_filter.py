"""Whisper가 조용한 소리에서 지어낸 글을 걸러 낸다(2026-11-30).

**아직 어디에도 연결하지 않았다.** 이 파일 하나만 사내로 가져가 사내 STT 코드에 합치려고 따로 만들었다.
파이썬 표준 라이브러리만 쓴다(다른 파일을 import하지 않는다). 실제 Whisper 응답으로는 확인하지 못했다.

하는 일 두 가지:

1. 문장 목록: 결과가 Whisper가 무음에서 자주 지어내는 문장(`DEFAULT_PHRASES`, `DEFAULT_PATTERNS`)뿐이면 버린다.
   띄어쓰기 · 문장 부호 · 대소문자가 달라도, 같은 문장이 여러 번 되풀이돼도 걸린다.
   목록은 흔히 알려진 것만 넣었다. **사내에서 실제로 나오는 문장을 모아 채운다.**
   "감사합니다", "네"처럼 면접에서 실제로 하는 말은 넣지 않는다(진짜 말이 지워진다).
2. 확률: 응답에 구간(segment)마다 `no_speech_prob`(말이 없을 확률)과 `avg_logprob`(확신 정도)가 있으면,
   말이 없을 확률이 높고 확신이 낮은 구간을 버린다. 기준의 기본값은 Whisper 자체의 기본값(0.6, -1.0)이다.
   이 값은 OpenAI 형식이면 요청에 `response_format=verbose_json`을 넣어야 온다. 값이 없으면 1번만 한다.

쓰는 법:

    stt_filter = HallucinationFilter()
    result = stt_filter.clean_response(body)   # body: Whisper 응답(JSON dict 또는 글자)
    text = result.text                          # 빈 글자면 그 조각은 버린다(화면 · 저장으로 보내지 않는다)

합칠 곳:

- 사내 코드: Whisper 응답을 받은 바로 뒤, 화면으로 보내거나 앞 문맥으로 쌓기 전.
  걸러 낸 글을 다음 조각의 앞 문맥(prompt)으로 넘기지 않아야 같은 말이 되풀이되지 않는다.
- 이 레포: `app/providers/whisper_http.py`의 `_transcribe`. `_extract_text`와 `drop_phrases` 비교를
  `clean_response(body).text`로 바꾸고, 기준값은 `config/providers.yaml`의 options로 받는다.

주의: `FilterResult.dropped`에는 걸러 낸 글이 들어 있다. 로그에는 이유와 건수만 남긴다.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any

# 무음에서 자주 지어내는 문장. 띄어쓰기 · 문장 부호는 비교할 때 지우므로 한 가지 모양만 적는다.
DEFAULT_PHRASES: tuple[str, ...] = (
    "시청해주셔서 감사합니다",
    "시청해 주셔서 고맙습니다",
    "구독과 좋아요 부탁드립니다",
    "구독과 좋아요 알림 설정 부탁드립니다",
    "구독 좋아요 알림 설정",
    "다음 영상에서 만나요",
    "다음 영상에서 뵙겠습니다",
    "영상 시청해주셔서 감사합니다",
    "Thank you for watching",
    "Thanks for watching",
    "Please subscribe",
    "ご視聴ありがとうございました",
)

# 이름처럼 바뀌는 부분이 있는 문장(정규식, 한 문장 전체와 맞아야 한다. 대소문자 무시)
DEFAULT_PATTERNS: tuple[str, ...] = (
    r"(MBC|KBS|SBS|YTN|JTBC) ?뉴스 ?\S{2,4}입니다",
    r"(한글 ?)?자막 ?(by|제공|제작)\b.*",
    r"자막 ?: ?.*",
)

REASON_PHRASE = "PHRASE"        # 문장 목록에 걸림
REASON_NO_SPEECH = "NO_SPEECH"  # 말이 없을 확률이 높고 확신이 낮음

_SENTENCE_END = re.compile(r"[.!?。！？…\n]+")
_KEEP = re.compile(r"[^0-9a-z가-힣ぁ-んァ-ヶ一-龥]+")


def _squash(text: str) -> str:
    """비교용: 전각을 반각으로, 소문자로, 글자 · 숫자만 남긴다."""
    return _KEEP.sub("", unicodedata.normalize("NFKC", text).lower())


@dataclass(frozen=True)
class FilterConfig:
    phrases: tuple[str, ...] = DEFAULT_PHRASES
    patterns: tuple[str, ...] = DEFAULT_PATTERNS
    no_speech_prob: float = 0.6   # 말이 없을 확률이 이보다 크고
    avg_logprob: float = -1.0     # 확신 정도가 이보다 작으면 버린다
    use_probability: bool = True  # False면 문장 목록만 본다


@dataclass
class FilterResult:
    text: str                                                   # 걸러 낸 뒤의 글. 빈 글자면 조각을 버린다
    dropped: list[tuple[str, str]] = field(default_factory=list)  # (이유, 걸러 낸 글). 글은 로그에 남기지 않는다

    @property
    def reasons(self) -> dict[str, int]:
        """이유별 건수(로그용)."""
        out: dict[str, int] = {}
        for reason, _ in self.dropped:
            out[reason] = out.get(reason, 0) + 1
        return out


class HallucinationFilter:
    def __init__(self, config: FilterConfig | None = None) -> None:
        self.config = config or FilterConfig()
        # 긴 문장부터 지워야 짧은 문장이 긴 문장의 일부를 먼저 지우지 않는다
        self._phrases = sorted({_squash(p) for p in self.config.phrases if _squash(p)}, key=len, reverse=True)
        self._patterns = [re.compile(p, re.IGNORECASE) for p in self.config.patterns]

    def is_phrase(self, text: str) -> bool:
        """글 전체가 지어낸 문장으로만 되어 있는가(되풀이 포함). 진짜 말이 한 낱말이라도 섞이면 False."""
        sentences = [s.strip() for s in _SENTENCE_END.split(unicodedata.normalize("NFKC", text)) if s.strip()]
        return bool(sentences) and all(self._sentence_is_phrase(s) for s in sentences)

    def _sentence_is_phrase(self, sentence: str) -> bool:
        if any(p.fullmatch(" ".join(sentence.split())) for p in self._patterns):
            return True
        rest = _squash(sentence)
        if not rest:
            return False
        for phrase in self._phrases:
            rest = rest.replace(phrase, "")
        return not rest

    def is_no_speech(self, segment: dict[str, Any]) -> bool:
        """구간의 확률 값으로 본 무음 여부. 값이 하나라도 없으면 False(버리지 않는다)."""
        if not self.config.use_probability:
            return False
        try:
            no_speech = float(segment["no_speech_prob"])
            logprob = float(segment["avg_logprob"])
        except (KeyError, TypeError, ValueError):
            return False
        return no_speech > self.config.no_speech_prob and logprob < self.config.avg_logprob

    def clean_text(self, text: str) -> FilterResult:
        """글자만 있을 때(확률 값이 없는 응답)."""
        text = (text or "").strip()
        if text and self.is_phrase(text):
            return FilterResult("", [(REASON_PHRASE, text)])
        return FilterResult(text)

    def clean_response(self, body: Any) -> FilterResult:
        """Whisper 응답 전체. `segments`가 있으면 구간마다 보고, 없으면 `text`만 본다."""
        if not isinstance(body, dict):
            return self.clean_text("" if body is None else str(body))
        segments = body.get("segments")
        if not isinstance(segments, list) or not segments:
            return self.clean_text(str(body.get("text") or ""))
        kept: list[str] = []
        dropped: list[tuple[str, str]] = []
        for seg in segments:
            if not isinstance(seg, dict):
                continue
            seg_text = str(seg.get("text") or "")
            if not seg_text.strip():
                continue
            if self.is_no_speech(seg):
                dropped.append((REASON_NO_SPEECH, seg_text.strip()))
            elif self.is_phrase(seg_text):
                dropped.append((REASON_PHRASE, seg_text.strip()))
            else:
                kept.append(seg_text)
        text = "".join(kept).strip()
        # 구간으로 나뉘어 한 문장이 된 경우를 위해 남은 글 전체도 한 번 본다
        if text and self.is_phrase(text):
            dropped.append((REASON_PHRASE, text))
            text = ""
        return FilterResult(text, dropped)
