from __future__ import annotations

import json

import pytest

from app.services.validators import (
    ResponseValidator,
    clean_fallback_speech,
    has_false_opening_anchor,
    is_near_duplicate,
    lexical_similarity,
    strip_think_blocks,
    truncate_at_punctuation,
    uses_personality_marker,
)


def response(speech: str, **overrides):
    data = {
        "speech": speech,
        "stance": "nuance",
        "references": [],
        "addressed_turn_id": None,
        "keywords": ["ideia"],
    }
    data.update(overrides)
    return json.dumps(data, ensure_ascii=False)


def validate(raw: str, *, recent=()):
    return ResponseValidator().validate(
        raw,
        speaker_name="Sócrates",
        participant_names=["Sócrates", "Buda", "Spinoza"],
        recent_speeches=recent,
    )


@pytest.mark.parametrize(
    "speech",
    [
        "Concordo plenamente, pois a premissa parece sólida.",
        "Eu discordo da ideia apresentada por uma razão simples.",
        "Essa fala ignora o elemento decisivo do tema.",
        "Como Sócrates disse, precisamos definir a derrota.",
        "Segundo Buda, o apego ao resultado nos confunde.",
        "O argumento anterior confunde causa e consequência.",
        "Retomando o que foi dito, falta examinar o contexto.",
    ],
)
def test_opening_turn_rejects_false_conversational_anchor(speech: str) -> None:
    result = ResponseValidator().validate(
        response(speech),
        speaker_name="Spinoza",
        participant_names=["Spinoza", "Sócrates", "Buda"],
        is_opening_turn=True,
    )

    assert result.valid is False
    assert any("primeira fala" in error for error in result.errors)


def test_opening_turn_accepts_a_direct_answer_to_user_topic() -> None:
    speech = "A derrota pode revelar causas táticas, físicas e psicológicas que ainda precisam de evidência."
    result = ResponseValidator().validate(
        response(speech),
        speaker_name="Spinoza",
        participant_names=["Spinoza", "Sócrates"],
        is_opening_turn=True,
    )

    assert result.valid is True
    assert has_false_opening_anchor(speech, ["Sócrates"]) is False


def test_opening_turn_rejects_reference_and_sanitizes_nonexistent_turn_id() -> None:
    result = ResponseValidator().validate(
        response(
            "A causa precisa ser examinada antes de qualquer conclusão.",
            references=["Sócrates"],
            addressed_turn_id="turno-inexistente",
        ),
        speaker_name="Spinoza",
        participant_names=["Spinoza", "Sócrates"],
        is_opening_turn=True,
    )

    assert result.valid is False
    assert sum("primeira fala" in error for error in result.errors) == 1
    assert result.raw_data is not None
    assert result.raw_data["addressed_turn_id"] is None


def test_opening_turn_sanitizes_filled_address_without_rejecting_direct_text() -> None:
    result = ResponseValidator().validate(
        response(
            "Examinar o tema exige distinguir explicação de desculpa.",
            addressed_turn_id="turno-alucinado",
        ),
        speaker_name="Sócrates",
        participant_names=["Sócrates", "Buda"],
        personality_markers=["examinar"],
        is_opening_turn=True,
    )

    assert result.valid is True
    assert result.repaired is True
    assert result.value is not None
    assert result.value.addressed_turn_id is None


@pytest.mark.parametrize(
    "sentinel",
    ["", "null", "None", "nenhum", "não se aplica", "sem turno anterior"],
)
def test_opening_turn_normalizes_empty_address_sentinels(sentinel: str) -> None:
    result = ResponseValidator().validate(
        response(
            "Examinar a pergunta exige definir primeiro o que chamamos de derrota.",
            addressed_turn_id=sentinel,
        ),
        speaker_name="Sócrates",
        participant_names=["Sócrates", "Buda"],
        personality_markers=["examinar"],
        is_opening_turn=True,
    )

    assert result.valid is True
    assert result.value is not None
    assert result.value.addressed_turn_id is None


def test_fallback_cannot_bypass_opening_turn_rule() -> None:
    with pytest.raises(ValueError, match="primeira fala|interlocutor"):
        ResponseValidator().fallback(
            response("Concordo com Sócrates, falta examinar a causa."),
            speaker_name="Spinoza",
            participant_names=["Spinoza", "Sócrates"],
            is_opening_turn=True,
        )


def test_removes_think_and_code_fence_before_json_validation() -> None:
    raw = '<think>raciocínio privado</think>\n```json\n' + response("Buda, essa distinção merece exame.") + "\n```"
    result = validate(raw)

    assert result.valid is True
    assert result.value is not None
    assert result.value.speech.startswith("Buda")
    assert "privado" not in strip_think_blocks(raw)


def test_rejects_more_than_260_characters() -> None:
    result = validate(response("palavra " * 40))

    assert result.valid is False
    assert any("máximo 260" in error for error in result.errors)


@pytest.mark.parametrize("speech", ["- primeiro ponto\n- segundo ponto", "**certeza** não basta", "# Título\nIdeia"])
def test_rejects_lists_and_markdown(speech: str) -> None:
    result = validate(response(speech))

    assert result.valid is False
    assert any("lista" in error or "Markdown" in error for error in result.errors)


def test_removes_own_speaker_prefix_as_a_repair() -> None:
    result = validate(response("Sócrates: Uma definição precisa preceder a certeza."))

    assert result.valid is True
    assert result.repaired is True
    assert result.value is not None
    assert result.value.speech == "Uma definição precisa preceder a certeza."


def test_removes_own_name_even_when_model_uses_it_as_subject() -> None:
    result = validate(response("Sócrates concorda, mas examina outra premissa."))

    assert result.valid is True
    assert result.repaired is True
    assert result.value is not None
    assert result.value.speech == "Concorda, mas examina outra premissa."


def test_detects_near_repetition_with_case_accents_and_punctuation() -> None:
    previous = "A liberdade exige compreender as causas que nos determinam."
    repeated = "A liberdade exige compreender as causas que nos determinam!"

    result = validate(response(repeated), recent=[previous])

    assert result.valid is False
    assert any("repete" in error for error in result.errors)
    assert lexical_similarity(previous, repeated) > 0.95
    assert is_near_duplicate(repeated, [previous]) is True


def test_detects_a_recent_sentence_copied_inside_a_longer_reply() -> None:
    previous = "A derrota está relacionada à qualidade de jogo, não ao resultado final."
    copied_with_padding = (
        "Concordo com Platão e acrescento uma ressalva. "
        "A derrota está relacionada à qualidade de jogo, não ao resultado final."
    )

    assert is_near_duplicate(copied_with_padding, [previous]) is True


def test_rejects_reference_to_nonparticipant() -> None:
    result = validate(response("A definição é insuficiente.", references=["Pessoa inventada"]))

    assert result.valid is False
    assert any("inexistentes" in error for error in result.errors)


def test_fallback_cleans_and_cuts_at_last_punctuation_without_splitting_word() -> None:
    long = "Sócrates: **Primeira ideia completa.** " + "argumentação " * 30
    repaired = ResponseValidator().fallback(
        response(long, stance="valor-inválido", references=["Buda", "Falso"]),
        speaker_name="Sócrates",
        participant_names=["Sócrates", "Buda"],
    )

    assert repaired.speech == "Primeira ideia completa."
    assert repaired.stance.value == "nuance"
    assert repaired.references == ["Buda"]
    assert len(repaired.speech) <= 260
    assert clean_fallback_speech("texto https://example.test privado") == "texto  privado"


def test_truncate_uses_word_boundary_when_no_punctuation_exists() -> None:
    text = "palavra pequena " * 30
    truncated = truncate_at_punctuation(text, limit=41)

    assert len(truncated) <= 41
    assert truncated.endswith("pequena") or truncated.endswith("palavra")
    assert not truncated.endswith("pequ")


def test_fallback_never_turns_malformed_metadata_into_spoken_text() -> None:
    malformed = "{'speech': {'nested': true}, 'stance': 'nuance'} 🤖"

    with pytest.raises(ValueError, match="extrair uma fala válida"):
        ResponseValidator().fallback(
            malformed,
            speaker_name="Sócrates",
            participant_names=["Sócrates", "Buda"],
        )


def test_fallback_extracts_speech_from_python_dict_without_speaking_the_dict() -> None:
    repaired = ResponseValidator().fallback(
        "{'speech': 'Buda, o apego à certeza também limita a investigação.', "
        "'stance': 'nuance', 'references': ['Buda'], "
        "'addressed_turn_id': None, 'keywords': ['apego']}",
        speaker_name="Sócrates",
        participant_names=["Sócrates", "Buda"],
    )

    assert repaired.speech == "Buda, o apego à certeza também limita a investigação."
    assert "speech" not in repaired.speech
    assert repaired.references == ["Buda"]


def test_fallback_accepts_plain_speech_but_not_json_wrapper() -> None:
    repaired = ResponseValidator().fallback(
        "Buda, compreender o apego muda a forma da pergunta.",
        speaker_name="Sócrates",
        participant_names=["Sócrates", "Buda"],
    )

    assert repaired.speech.startswith("Buda")
    with pytest.raises(ValueError):
        ResponseValidator().fallback(
            '{"stance":"nuance","keywords":[]}',
            speaker_name="Sócrates",
            participant_names=["Sócrates", "Buda"],
        )


def test_fallback_completes_missing_final_punctuation() -> None:
    repaired = ResponseValidator().fallback(
        response("Examinar a causa exige separar evidência de desculpa"),
        speaker_name="Sócrates",
        participant_names=["Sócrates", "Buda"],
        personality_markers=["examinar"],
    )

    assert repaired.speech == "Examinar a causa exige separar evidência de desculpa."


def test_fallback_recovers_only_speech_from_truncated_object() -> None:
    repaired = ResponseValidator().fallback(
        'resultado: {"speech": "A certeza também deve aceitar exame., "stance": "nuance"',
        speaker_name="Sócrates",
        participant_names=["Sócrates", "Buda"],
    )

    assert repaired.speech == "A certeza também deve aceitar exame."
    assert "stance" not in repaired.speech


def test_fallback_cannot_bypass_recent_speech_similarity() -> None:
    previous = "A derrota está relacionada à qualidade de jogo, não ao resultado final."

    with pytest.raises(ValueError, match="repete uma fala recente"):
        ResponseValidator().fallback(
            "''A derrota está relacionada à qualidade de jogo, não ao resultado final.'',",
            speaker_name="Sócrates",
            participant_names=["Sócrates", "Platão"],
            recent_speeches=[previous],
        )


def test_removes_broken_wrapping_quotes_before_display_and_tts() -> None:
    result = validate(response("''Uma distinção nova merece exame.'',"))

    assert result.valid is True
    assert result.repaired is True
    assert result.value is not None
    assert result.value.speech == "Uma distinção nova merece exame."

    fallback = ResponseValidator().fallback(
        "''Outra ideia realmente distinta.'',",
        speaker_name="Sócrates",
        participant_names=["Sócrates", "Buda"],
    )
    assert fallback.speech == "Outra ideia realmente distinta."


def test_requires_complete_sentence_and_character_lexicon_when_requested() -> None:
    validator = ResponseValidator()
    missing_style = validator.validate(
        response("Uma resposta genérica termina aqui."),
        speaker_name="Kali",
        participant_names=["Kali", "Sócrates"],
        personality_markers=["tempo", "corte", "ego"],
    )
    unfinished = validator.validate(
        response("O tempo transforma uma certeza incompleta"),
        speaker_name="Kali",
        participant_names=["Kali", "Sócrates"],
        personality_markers=["tempo", "corte", "ego"],
    )

    assert missing_style.valid is False
    assert any("marcador lexical" in error for error in missing_style.errors)
    assert unfinished.valid is False
    assert any("pontuação final" in error for error in unfinished.errors)
    assert uses_personality_marker("O corte revela o apego.", ["tempo", "corte"])
