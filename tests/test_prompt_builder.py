from __future__ import annotations

import json
from pathlib import Path

from app.services.prompt_builder import PromptBuilder, estimate_tokens


CHARACTER = {
    "id": "socrates",
    "name": "Sócrates",
    "agent_prompt": "Teste definições, revele contradições e examine certezas sem concluir tudo.",
    "preferred_concepts": ["definição", "coerência"],
    "avoid": ["resposta dogmática"],
}

SPINOZA = {
    "id": "baruch-spinoza",
    "name": "Baruch Spinoza",
    "argumentative_style": "Reconstrói relações causais antes de julgar.",
    "agent_prompt": "Troque condenação por compreensão precisa dos afetos e das causas.",
    "voice_signature": "Geometria dos afetos: torna explícita a cadeia causal da posição.",
    "speech_rhythm": "Calmo e encadeado por causa e efeito.",
    "rhetorical_moves": ["reconstruir a cadeia causal", "nomear o afeto ativo"],
    "lexical_markers": ["causa", "afeto", "necessidade"],
    "preferred_concepts": ["causalidade", "potência"],
    "avoid": ["condenação moral"],
}


def rendered(messages: list[dict[str, str]]) -> str:
    return "\n".join(message["content"] for message in messages)


def test_includes_topic_agent_prompt_summary_and_recent_turns() -> None:
    builder = PromptBuilder(num_ctx=8192)
    messages = builder.build(
        character=CHARACTER,
        topic="A verdade deve ser útil?",
        summary={"thesis": "Utilidade e verdade ainda estão em tensão."},
        recent_turns=[
            {"id": "t1", "speaker_name": "Buda", "speech": "O apego ao útil distorce."}
        ],
    )
    text = rendered(messages)

    assert [message["role"] for message in messages] == ["system", "user"]
    assert "A verdade deve ser útil?" in text
    assert CHARACTER["agent_prompt"] in text
    assert "Utilidade e verdade ainda estão em tensão." in text
    assert "O apego ao útil distorce." in text
    assert "Sócrates" in text
    payload = json.loads(messages[1]["content"].split("\n", 1)[1])
    assert payload["TERMOS_DO_TEMA"] == ["verdade", "deve", "ser", "útil"]
    assert "TEMA_ORIGINAL" in messages[1]["content"]
    assert "TERMOS_DO_TEMA" in messages[1]["content"]
    assert "dúvida ou proposição central do usuário" in messages[1]["content"]


def test_includes_intervention_movement_and_priority_interlocutor() -> None:
    text = rendered(
        PromptBuilder().build(
            character=CHARACTER,
            topic="O livre-arbítrio existe?",
            movement="discordancia",
            priority_interlocutor="Spinoza",
            recent_intervention="Diferenciem liberdade jurídica de liberdade causal.",
            force_direct_reference=True,
        )
    )

    assert '"MOVIMENTO_RETORICO":"discordancia"' in text
    assert '"INTERLOCUTOR_PRIORITARIO":"Spinoza"' in text
    assert "Diferenciem liberdade jurídica" in text
    assert '"REFERENCIA_DIRETA_SOLICITADA":true' in text


def test_each_character_receives_a_distinct_voice_contract() -> None:
    socrates = {
        **CHARACTER,
        "argumentative_style": "Examina definições por contraexemplo.",
        "voice_signature": "Curiosidade incisiva que expõe uma contradição.",
        "speech_rhythm": "Uma distinção curta e, quando útil, uma pergunta precisa.",
        "rhetorical_moves": ["pedir uma definição", "testar por contraexemplo"],
        "lexical_markers": ["definir", "examinar", "então"],
    }
    socrates_system = PromptBuilder().build(
        character=socrates,
        topic="A liberdade depende de compreender as causas?",
    )[0]["content"]
    spinoza_system = PromptBuilder().build(
        character=SPINOZA,
        topic="A liberdade depende de compreender as causas?",
    )[0]["content"]

    assert socrates_system != spinoza_system
    assert "Curiosidade incisiva" in socrates_system
    assert "pedir uma definição" in socrates_system
    assert "Geometria dos afetos" in spinoza_system
    assert "reconstruir a cadeia causal" in spinoza_system
    assert "LÉXICO CARACTERÍSTICO" in socrates_system
    assert "RITMO E SINTAXE" in spinoza_system


def test_most_recent_argument_is_an_explicit_response_anchor() -> None:
    messages = PromptBuilder().build(
        character=SPINOZA,
        topic="A verdade deve ser útil?",
        recent_turns=[
            {"id": "t1", "speaker_name": "Hipátia", "speech": "Sem evidência, utilidade vira pretexto."},
            {"id": "t2", "speaker_name": "Sócrates", "speech": "Qual critério separa pretexto e benefício?"},
        ],
    )
    payload = json.loads(messages[1]["content"].split("\n", 1)[1])

    assert payload["ARGUMENTO_RECENTE_OBRIGATORIO"] == payload["ULTIMAS_FALAS"][-1]
    assert payload["ARGUMENTO_RECENTE_OBRIGATORIO"]["id"] == "t2"
    assert payload["FOCO_AUTORAL_OBRIGATORIO"]["personagem"] == "Baruch Spinoza"
    assert payload["FOCO_AUTORAL_OBRIGATORIO"]["marcador_lexical"] in SPINOZA["lexical_markers"]
    assert "responda à ideia dele com contribuição inédita" in messages[1]["content"]
    assert "não a parafraseie" in messages[1]["content"]


def test_each_turn_reinforces_original_topic_review() -> None:
    messages = PromptBuilder().build(
        character=SPINOZA,
        topic="A ordem é superior ao caos?",
        recent_turns=[
            {
                "id": "t1",
                "speaker_name": "Satanás",
                "speech": "A ordem também veste máscara de poder.",
            }
        ],
    )
    payload = json.loads(messages[1]["content"].split("\n", 1)[1])

    assert "Revise mentalmente o TEMA_ORIGINAL" in messages[0]["content"]
    assert "REVISAO_DO_TEMA_A_CADA_FALA" in payload
    assert "natural, procedural e dinâmico" in messages[1]["content"]
    assert "eixo central do usuário" in payload["REVISAO_DO_TEMA_A_CADA_FALA"]


def test_opening_turn_answers_user_without_inventing_previous_speech() -> None:
    messages = PromptBuilder().build(
        character=SPINOZA,
        topic="O que pode explicar a derrota do Brasil para a Noruega?",
    )
    payload = json.loads(messages[1]["content"].split("\n", 1)[1])

    assert payload["EH_PRIMEIRA_FALA"] is True
    assert payload["ARGUMENTO_RECENTE_OBRIGATORIO"] is None
    assert payload["INTERLOCUTOR_PRIORITARIO"] is None
    assert "responda diretamente à pergunta do usuário" in messages[1]["content"]
    assert "não abra com concordância" in messages[0]["content"]


def test_non_opening_turn_is_explicitly_marked() -> None:
    messages = PromptBuilder().build(
        character=SPINOZA,
        topic="A verdade deve ser útil?",
        recent_turns=[
            {"id": "t1", "speaker_name": "Sócrates", "speech": "Definir utilidade vem primeiro."}
        ],
    )
    payload = json.loads(messages[1]["content"].split("\n", 1)[1])

    assert payload["EH_PRIMEIRA_FALA"] is False


def test_preserves_factual_roles_and_forbids_invented_event_details() -> None:
    system = PromptBuilder().build(
        character=SPINOZA,
        topic="O que explica a derrota do Brasil para a Noruega?",
    )[0]["content"]

    assert "Não troque vencedor e derrotado" in system
    assert "não invente placar" in system
    assert "raciocine de forma condicional" in system


def test_all_built_in_characters_have_unique_voice_contracts() -> None:
    catalog_path = Path(__file__).parents[1] / "app" / "data" / "characters.json"
    characters = json.loads(catalog_path.read_text(encoding="utf-8"))
    contract_fields = ("voice_signature", "speech_rhythm", "rhetorical_moves", "lexical_markers")

    assert len(characters) >= 40
    for field in contract_fields:
        normalized = {
            json.dumps(character[field], ensure_ascii=False, sort_keys=True)
            for character in characters
        }
        assert len(normalized) == len(characters), f"Contrato duplicado no campo {field}"


def test_compacts_old_content_to_stay_inside_estimated_budget() -> None:
    builder = PromptBuilder(num_ctx=3000, reserved_output_tokens=700)
    recent_turns = [
        {
            "id": f"turn-{index}",
            "speaker_id": "agente",
            "speech": (f"Argumento {index} " + "muito extenso " * 30),
        }
        for index in range(30)
    ]
    messages = builder.build(
        character=CHARACTER,
        topic="Como memória e identidade se relacionam?",
        summary={
            "thesis": "síntese " * 500,
            "agreements": ["acordo " * 100],
            "disagreements": ["divergência " * 100],
        },
        recent_turns=recent_turns,
        open_questions=[f"questão {index} " * 20 for index in range(10)],
        avoid_repetition=[f"tese {index} " * 20 for index in range(20)],
    )

    combined = rendered(messages)
    # A instrução fixa que introduz o JSON não participa do orçamento interno.
    assert estimate_tokens(combined) <= builder.input_budget + 120
    payload = json.loads(messages[1]["content"].split("\n", 1)[1])
    assert len(payload["ULTIMAS_FALAS"]) >= 6
    assert payload["ULTIMAS_FALAS"][-1]["id"] == "turn-29"
    assert "Argumento 0" not in combined
