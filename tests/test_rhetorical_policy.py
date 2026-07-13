from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from app.services.prompt_builder import PromptBuilder
from app.services.rhetorical_policy import (
    CHARACTER_PROFILES,
    OPENING_WEIGHTS,
    PAIR_POLICIES,
    PROFILE_WEIGHTS,
    RhetoricalDecision,
    RhetoricalPolicy,
)


def test_all_default_characters_have_explicit_profile() -> None:
    catalog = json.loads(
        Path("app/data/characters.json").read_text(encoding="utf-8")
    )

    assert {character["id"] for character in catalog} == set(CHARACTER_PROFILES)
    assert all(profile in PROFILE_WEIGHTS for profile in CHARACTER_PROFILES.values())


def test_decision_is_deterministic_for_same_context_seed() -> None:
    policy = RhetoricalPolicy()
    left = [
        policy.choose(speaker_id="jave", interlocutor_id="satanas", seed=f"session:{turn}")
        for turn in range(100)
    ]
    right = [
        policy.choose(speaker_id="jave", interlocutor_id="satanas", seed=f"session:{turn}")
        for turn in range(100)
    ]

    assert [item.movement for item in left] == [item.movement for item in right]
    assert [item.guidance for item in left] == [item.guidance for item in right]


def test_jave_and_satanas_rarely_agree_and_usually_confront() -> None:
    policy = RhetoricalPolicy()
    decisions = [
        policy.choose(speaker_id="jave", interlocutor_id="satanas", seed=f"pair:{index}")
        for index in range(5_000)
    ]
    counts = Counter(item.movement for item in decisions)

    assert counts["concordancia"] / len(decisions) < 0.04
    assert (counts["discordancia"] + counts["provocacao"]) / len(decisions) > 0.68
    assert counts["concordancia"] > 0
    assert all(item.strict_tension for item in decisions)


def test_jave_satanas_policy_is_symmetric_and_encodes_rare_agreement() -> None:
    policy = RhetoricalPolicy()
    jave_answers = dict(policy.weights_for("jave", "satanas"))
    satanas_answers = dict(policy.weights_for("satanas", "jave"))

    assert jave_answers == satanas_answers
    assert jave_answers["concordancia"] == 2
    assert jave_answers["discordancia"] + jave_answers["provocacao"] == 74


def test_strong_pair_rejects_declared_consensus_only_when_movement_conflicts() -> None:
    policy = RhetoricalPolicy()

    def find_decision(
        speaker: str, target: str, movement: str, prefix: str
    ) -> RhetoricalDecision:
        for index in range(10_000):
            decision = policy.choose(
                speaker_id=speaker,
                interlocutor_id=target,
                seed=f"{prefix}:{index}",
            )
            if decision.movement == movement:
                return decision
        raise AssertionError(f"Movimento {movement} não foi sorteado")

    confront = find_decision("satanas", "jave", "discordancia", "strict")

    assert policy.stance_conflict(confront, "concordancia")
    assert policy.stance_conflict(confront, "sintese")
    assert policy.stance_conflict(confront, "discordancia") is None

    nuanced = find_decision("jave", "satanas", "nuance", "nuanced")
    assert policy.stance_conflict(nuanced, "concordancia")
    assert policy.stance_conflict(nuanced, "nuance") is None

    rare_agreement = find_decision("jave", "satanas", "concordancia", "rare")
    assert policy.stance_conflict(rare_agreement, "concordancia") is None


def test_custom_character_uses_balanced_policy_without_invented_relationship() -> None:
    policy = RhetoricalPolicy()

    assert dict(policy.weights_for("custom-local", "jave")) == {
        "discordancia": 30,
        "nuance": 25,
        "concordancia": 20,
        "pergunta": 10,
        "sintese": 10,
        "provocacao": 5,
    }
    assert policy.pair_policy("custom-local", "jave") is None


def test_opening_avoids_empty_agreement_and_has_no_previous_interlocutor() -> None:
    policy = RhetoricalPolicy()

    assert dict(policy.weights_for("jave", None)) == dict(OPENING_WEIGHTS)
    assert OPENING_WEIGHTS["concordancia"] == 0
    assert OPENING_WEIGHTS["discordancia"] == 0
    assert OPENING_WEIGHTS["nuance"] == 60
    decision = policy.choose(speaker_id="jave", interlocutor_id=None, seed="abertura")
    assert decision.relationship == "abertura dirigida ao tema do usuário"


def test_every_profile_must_realize_the_orchestrated_movement() -> None:
    policy = RhetoricalPolicy()
    decision = policy.choose(
        speaker_id="carl-jung",
        interlocutor_id="platao",
        seed="stance-realizada",
    )

    assert policy.stance_conflict(decision, decision.movement) is None
    other = next(item for item in PROFILE_WEIGHTS["analitico"] if item != decision.movement)
    assert policy.stance_conflict(decision, other)


def test_prompt_exposes_relationship_and_expected_movement() -> None:
    messages = PromptBuilder().build(
        character={
            "name": "Javé",
            "agent_prompt": "Pense em responsabilidade, justiça, limite e consequência.",
            "argumentative_style": "Solene e breve.",
            "preferred_concepts": ["responsabilidade"],
            "avoid": [],
        },
        topic="Como responsabilidade e liberdade podem coexistir?",
        movement="discordancia",
        priority_interlocutor="Satanás",
        relationship_guidance={
            "relacao": "oposição normativa e adversarial",
            "movimento_esperado": "discordancia",
            "instrucao": "Conteste uma premissa específica.",
            "tensao_forte": True,
        },
    )

    assert "ORIENTACAO_RELACIONAL" in messages[1]["content"]
    assert "oposição normativa e adversarial" in messages[1]["content"]
    assert '"movimento_esperado":"discordancia"' in messages[1]["content"]


def test_declared_pair_weights_are_normalized() -> None:
    assert all(sum(policy.weights.values()) == 100 for policy in PAIR_POLICIES.values())
    assert all(sum(weights.values()) == 100 for weights in PROFILE_WEIGHTS.values())


def test_declared_stance_cannot_hide_opposite_polarity_in_speech() -> None:
    policy = RhetoricalPolicy()
    disagreement = RhetoricalDecision(
        movement="discordancia",
        weights={},
        relationship="oposição normativa e adversarial",
        guidance="Conteste a premissa.",
        strict_tension=True,
    )
    agreement = RhetoricalDecision(
        movement="concordancia",
        weights={},
        relationship="perfil conciliador",
        guidance="Desenvolva uma premissa comum.",
    )

    assert policy.speech_conflict(
        disagreement,
        "Concordo com Javé: sua premissa resolve a questão.",
    )
    assert policy.speech_conflict(
        disagreement,
        "Javé, sua premissa parece correta e encerra a questão.",
    )
    assert policy.speech_conflict(
        disagreement,
        "Discordo de Javé: limite sem exame pode apenas proteger o poder.",
    ) is None
    assert policy.speech_conflict(
        agreement,
        "Discordo dessa visão; ela ignora o custo humano.",
    )
    assert policy.speech_conflict(
        agreement,
        "Não concordo com essa visão; ela ignora o custo humano.",
    )
    assert policy.speech_conflict(
        agreement,
        "Essa premissa não se sustenta diante das consequências.",
    )
    assert policy.speech_conflict(
        disagreement,
        "Não discordo dessa conclusão, embora eu chegue a ela por outro caminho.",
    )


def test_rare_agreement_in_strong_pair_must_preserve_a_real_tension() -> None:
    policy = RhetoricalPolicy()
    rare_agreement = RhetoricalDecision(
        movement="concordancia",
        weights={},
        relationship="oposição normativa e adversarial",
        guidance="Convirja apenas de forma estreita.",
        strict_tension=True,
    )

    assert policy.speech_conflict(
        rare_agreement,
        "Concordo com Satanás: chegamos à mesma conclusão.",
    )
    assert policy.speech_conflict(
        rare_agreement,
        "Concordo apenas quanto ao risco, mas justiça e acusação partem de fundamentos opostos.",
    ) is None


def test_opening_semantics_reject_fake_interlocutor_but_allow_direct_answer() -> None:
    policy = RhetoricalPolicy()
    opening = RhetoricalDecision(
        movement="nuance",
        weights=OPENING_WEIGHTS,
        relationship="abertura dirigida ao tema do usuário",
        guidance="Enquadre o tema.",
    )

    assert policy.speech_conflict(
        opening,
        "Concordo. A justiça deve orientar esta questão.",
        is_opening_turn=True,
    )
    assert policy.speech_conflict(
        opening,
        "A justiça começa quando examinamos quem assume as consequências.",
        is_opening_turn=True,
    ) is None


def test_question_movement_is_realized_in_the_text() -> None:
    policy = RhetoricalPolicy()
    question = RhetoricalDecision(
        movement="pergunta",
        weights={},
        relationship="perfil dialetico",
        guidance="Teste uma premissa.",
    )
    nuance = RhetoricalDecision(
        movement="nuance",
        weights={},
        relationship="perfil analitico",
        guidance="Faça uma distinção.",
    )

    assert policy.speech_conflict(
        question,
        "Uma definição precisa separar causa e justificativa.",
    )
    assert policy.speech_conflict(
        question,
        "Qual fato distinguiria causa de mera coincidência?",
    ) is None
    assert policy.speech_conflict(
        nuance,
        "Qual é a causa? E qual é a evidência?",
    )
