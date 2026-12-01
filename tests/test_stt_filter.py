"""Whisper가 지어낸 글 걸러 내기(app/providers/stt_filter.py). 이 모듈은 아직 연결하지 않았다."""

from app.providers.stt_filter import (REASON_NO_SPEECH, REASON_PHRASE, FilterConfig, HallucinationFilter)

f = HallucinationFilter()


def test_phrase_ignores_spacing_and_punctuation():
    assert f.is_phrase("시청해주셔서 감사합니다")
    assert f.is_phrase(" 시청해 주셔서 감사합니다. ")
    assert f.is_phrase("구독과 좋아요, 부탁드립니다!")
    assert f.is_phrase("thanks for watching!")
    assert f.is_phrase("Ｔｈａｎｋ ｙｏｕ ｆｏｒ ｗａｔｃｈｉｎｇ．")


def test_phrase_repeated():
    assert f.is_phrase("시청해주셔서 감사합니다. 시청해주셔서 감사합니다.")
    assert f.is_phrase("시청해주셔서 감사합니다 구독과 좋아요 부탁드립니다")


def test_patterns():
    assert f.is_phrase("MBC 뉴스 이덕영입니다.")
    assert f.is_phrase("한글자막 by 한효정")
    assert not f.is_phrase("MBC 뉴스를 자주 봅니다.")


def test_real_speech_is_kept():
    for text in ["감사합니다", "네", "시청해주셔서 감사합니다 라는 문구를 넣었습니다",
                 "프로젝트에서 자막 제공 기능을 맡았습니다", ""]:
        assert not f.is_phrase(text), text
    assert f.clean_text(" 감사합니다. ").text == "감사합니다."


def test_clean_text_drops_phrase():
    r = f.clean_text("시청해주셔서 감사합니다.")
    assert r.text == "" and r.reasons == {REASON_PHRASE: 1}


def test_no_speech_segment_dropped():
    body = {"text": " 네 맞습니다. 아 그렇군요.", "segments": [
        {"text": " 네 맞습니다.", "no_speech_prob": 0.1, "avg_logprob": -0.3},
        {"text": " 아 그렇군요.", "no_speech_prob": 0.9, "avg_logprob": -1.4},
    ]}
    r = f.clean_response(body)
    assert r.text == "네 맞습니다."
    assert r.reasons == {REASON_NO_SPEECH: 1}


def test_both_conditions_needed():
    # 말이 없을 확률이 높아도 확신이 높으면 남긴다(Whisper 자체의 기준과 같다)
    body = {"segments": [{"text": " 백엔드를 맡았습니다.", "no_speech_prob": 0.8, "avg_logprob": -0.2}]}
    assert f.clean_response(body).text == "백엔드를 맡았습니다."


def test_missing_probability_falls_back_to_phrases():
    body = {"segments": [{"text": " 시청해주셔서 감사합니다."}, {"text": " 자기소개 부탁드립니다."}]}
    r = f.clean_response(body)
    assert r.text == "자기소개 부탁드립니다." and r.reasons == {REASON_PHRASE: 1}


def test_phrase_split_across_segments():
    body = {"segments": [{"text": " 시청해주셔서"}, {"text": " 감사합니다."}]}
    assert f.clean_response(body).text == ""


def test_plain_string_and_text_only_body():
    assert f.clean_response("구독과 좋아요 부탁드립니다").text == ""
    assert f.clean_response({"text": " 안녕하세요. "}).text == "안녕하세요."
    assert f.clean_response(None).text == ""


def test_config_overrides():
    g = HallucinationFilter(FilterConfig(phrases=("테스트 문장",), patterns=(), use_probability=False))
    assert g.is_phrase("테스트문장.") and not g.is_phrase("시청해주셔서 감사합니다")
    body = {"segments": [{"text": " 네.", "no_speech_prob": 0.99, "avg_logprob": -3.0}]}
    assert g.clean_response(body).text == "네."
