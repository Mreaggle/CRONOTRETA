"""Política determinística de movimentos e relações entre arquétipos."""

from __future__ import annotations

import hashlib
import random
import re
import unicodedata
from dataclasses import dataclass
from typing import Mapping


MOVEMENTS = (
    "discordancia",
    "nuance",
    "concordancia",
    "pergunta",
    "sintese",
    "provocacao",
)


_EXPLICIT_AGREEMENT_RE = re.compile(
    r"\b(?:eu\s+)?(?:concordo|concordaria)\b|"
    r"\b(?:estou|fico)\s+de\s+acordo\b|"
    r"\b(?:aceito|compartilho)\s+(?:essa|esta|a|sua)\s+"
    r"(?:premissa|posicao|visao|ideia|conclusao)\b|"
    r"\b(?:voce|tu|jave|satanas)\s+(?:tem|tens)\s+razao\b|"
    r"\b(?:essa|esta|a|sua)\s+(?:premissa|posicao|visao|ideia|conclusao)\s+"
    r"(?:e|parece)\s+(?:correta|valida|justa)\b|"
    r"\b(?:isso|isto)\s+(?:e|parece)\s+(?:correto|verdadeiro|justo)\b"
)
_EXPLICIT_DISAGREEMENT_RE = re.compile(
    r"\b(?:eu\s+)?(?:discordo|discordaria|contesto)\b|"
    r"\bnao\s+(?:concordo|aceito|compartilho)\b|"
    r"\brejeito\s+(?:essa|esta|a|sua)\s+"
    r"(?:premissa|posicao|visao|ideia|conclusao)\b|"
    r"\b(?:essa|esta|a|sua)\s+premissa\s+"
    r"(?:(?:e|parece)\s+(?:falsa|falha|incorreta)|nao\s+se\s+sustenta)\b|"
    r"\b(?:isso|isto)\s+(?:nao\s+procede|e\s+(?:falso|incorreto))\b"
)
_QUALIFIED_TENSION_RE = re.compile(
    r"\b(?:mas|porem|contudo|entretanto|todavia|embora|apenas|somente|"
    r"parcialmente|ressalva|limite|ainda\s+assim|ainda\s+que|em\s+parte|"
    r"neste\s+ponto|quanto\s+a|sem\s+que|so\s+que)\b"
)


def _normalize_for_polarity(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", str(text).casefold())
    unaccented = "".join(
        character for character in decomposed if not unicodedata.combining(character)
    )
    return " ".join(re.findall(r"[\w]+", unaccented, flags=re.UNICODE))


@dataclass(frozen=True, slots=True)
class RhetoricalDecision:
    movement: str
    weights: Mapping[str, int]
    relationship: str
    guidance: str
    strict_tension: bool = False


PROFILE_WEIGHTS: dict[str, dict[str, int]] = {
    "conciliador": {
        "discordancia": 15,
        "nuance": 30,
        "concordancia": 28,
        "pergunta": 10,
        "sintese": 15,
        "provocacao": 2,
    },
    "dialetico": {
        "discordancia": 32,
        "nuance": 25,
        "concordancia": 12,
        "pergunta": 18,
        "sintese": 8,
        "provocacao": 5,
    },
    "analitico": {
        "discordancia": 22,
        "nuance": 34,
        "concordancia": 14,
        "pergunta": 17,
        "sintese": 11,
        "provocacao": 2,
    },
    "adversarial": {
        "discordancia": 42,
        "nuance": 20,
        "concordancia": 7,
        "pergunta": 10,
        "sintese": 5,
        "provocacao": 16,
    },
    "autoritativo": {
        "discordancia": 35,
        "nuance": 21,
        "concordancia": 12,
        "pergunta": 8,
        "sintese": 12,
        "provocacao": 12,
    },
    "transformador": {
        "discordancia": 31,
        "nuance": 25,
        "concordancia": 10,
        "pergunta": 9,
        "sintese": 8,
        "provocacao": 17,
    },
}


# Todos os personagens padrão têm uma inclinação explícita. Personagens
# personalizados usam o perfil equilibrado, pois sua visão não pode ser inferida
# com segurança apenas pelo nome ou categoria.
CHARACTER_PROFILES: dict[str, str] = {
    "buda": "conciliador",
    "jesus-cristo": "conciliador",
    "socrates": "dialetico",
    "platao": "dialetico",
    "pitagoras": "analitico",
    "jave": "autoritativo",
    "exu": "transformador",
    "satanas": "adversarial",
    "apolo": "autoritativo",
    "dagda": "conciliador",
    "perun": "autoritativo",
    "hermes-trismegisto": "analitico",
    "giordano-bruno": "dialetico",
    "odin": "autoritativo",
    "maome": "conciliador",
    "albert-einstein": "analitico",
    "nikola-tesla": "transformador",
    "lao-tse": "conciliador",
    "confucio": "conciliador",
    "zaratustra": "autoritativo",
    "krishna": "conciliador",
    "shiva": "transformador",
    "atena": "analitico",
    "dionisio": "transformador",
    "prometeu": "dialetico",
    "hecate": "analitico",
    "anubis": "autoritativo",
    "isis": "conciliador",
    "thoth": "analitico",
    "quetzalcoatl": "conciliador",
    "amaterasu": "conciliador",
    "sun-wukong": "adversarial",
    "kali": "transformador",
    "friedrich-nietzsche": "adversarial",
    "baruch-spinoza": "analitico",
    "hipatia": "analitico",
    "carl-jung": "analitico",
    "simone-de-beauvoir": "dialetico",
    "alan-turing": "analitico",
    "marie-curie": "analitico",
    "sun-tzu": "analitico",
    "cleopatra": "transformador",
    "michael-jackson": "transformador",
    "tupac-shakur": "adversarial",
    "leonardo-da-vinci": "analitico",
    "maquiavel": "adversarial",
    "ada-lovelace": "analitico",
    "zumbi-dos-palmares": "autoritativo",
    "fernando-pessoa": "analitico",
    "george-orwell": "adversarial",
}


def _weights(
    discordancia: int,
    nuance: int,
    concordancia: int,
    pergunta: int,
    sintese: int,
    provocacao: int,
) -> dict[str, int]:
    values = dict(
        zip(MOVEMENTS, (discordancia, nuance, concordancia, pergunta, sintese, provocacao))
    )
    if sum(values.values()) != 100:
        raise ValueError("Pesos retóricos devem somar 100")
    return values


@dataclass(frozen=True, slots=True)
class PairPolicy:
    label: str
    weights: Mapping[str, int]
    guidance: str
    strict_tension: bool = False


PAIR_POLICIES: dict[frozenset[str], PairPolicy] = {
    frozenset(("jave", "satanas")): PairPolicy(
        "oposição entre responsabilidade normativa e acusação adversarial",
        _weights(55, 15, 2, 7, 2, 19),
        "Preserve a tensão entre justiça, limite e responsabilidade, de um lado, e "
        "acusação das premissas e do poder, do outro. Uma convergência só pode ser "
        "estreita e deve manter razões distintas; nunca produza consenso confortável.",
        True,
    ),
    frozenset(("apolo", "dionisio")): PairPolicy(
        "tensão entre medida e desordem vital",
        _weights(46, 23, 5, 7, 4, 15),
        "Confronte medida e forma com vitalidade e ruptura, reconhecendo apenas "
        "limites concretos do próprio extremo.",
        True,
    ),
    frozenset(("platao", "dionisio")): PairPolicy(
        "tensão entre ordem racional e experiência extática",
        _weights(40, 28, 7, 10, 5, 10),
        "Faça a ordem racional responder ao valor ou ao risco da experiência corporal, "
        "sem apagar a diferença entre ambas.",
    ),
    frozenset(("jave", "prometeu")): PairPolicy(
        "tensão entre limite responsável e rebeldia criadora",
        _weights(44, 25, 6, 8, 5, 12),
        "Ponha limite, consequência e responsabilidade em confronto com emancipação, "
        "acesso ao conhecimento e custo do progresso.",
    ),
    frozenset(("jesus-cristo", "friedrich-nietzsche")): PairPolicy(
        "tensão entre compaixão e crítica genealógica da moral",
        _weights(42, 28, 5, 10, 5, 10),
        "Não dissolva a tensão entre dignidade compassiva e suspeita sobre "
        "ressentimento, conformismo e origem dos valores.",
    ),
    frozenset(("confucio", "sun-wukong")): PairPolicy(
        "tensão entre prática social e irreverência antiautoritária",
        _weights(38, 28, 7, 10, 5, 12),
        "Faça hábito, exemplo e responsabilidade responderem à adaptação irreverente "
        "e à crítica da autoridade pomposa.",
    ),
}


BALANCED_WEIGHTS = _weights(30, 25, 20, 10, 10, 5)

# A primeira fala não concorda nem discorda de um interlocutor inexistente. Ela
# enquadra o tema, formula uma distinção ou abre uma pergunta diretamente ao
# usuário. Concordância e discordância ficam zeradas porque ambas pressupõem um
# interlocutor; o primeiro agente ainda pode problematizar o tema por nuance ou
# provocação sem fingir que alguém do conselho já falou.
OPENING_WEIGHTS = _weights(0, 60, 0, 20, 15, 5)


MOVEMENT_GUIDANCE = {
    "discordancia": (
        "Conteste uma premissa ou consequência específica do interlocutor e ofereça "
        "uma razão própria; não negue por reflexo."
    ),
    "nuance": (
        "Preserve o ponto válido e altere seu alcance por uma distinção "
        "característica do personagem."
    ),
    "concordancia": (
        "Concorde apenas com uma premissa identificável e desenvolva uma "
        "consequência inédita pela sua própria visão."
    ),
    "pergunta": (
        "Teste uma suposição central com uma única pergunta que somente este "
        "personagem faria."
    ),
    "sintese": (
        "Formule uma síntese provisória que preserve a divergência real, sem "
        "declarar vencedor."
    ),
    "provocacao": (
        "Exponha o custo, paradoxo ou interesse oculto da posição anterior sem "
        "insulto ou crueldade."
    ),
}


class RhetoricalPolicy:
    """Escolhe um movimento ponderado sem perder reprodutibilidade."""

    def weights_for(self, speaker_id: str, interlocutor_id: str | None = None) -> Mapping[str, int]:
        if interlocutor_id is None:
            return OPENING_WEIGHTS
        pair = self.pair_policy(speaker_id, interlocutor_id)
        if pair:
            return pair.weights
        profile = CHARACTER_PROFILES.get(speaker_id)
        return PROFILE_WEIGHTS.get(profile or "", BALANCED_WEIGHTS)

    @staticmethod
    def pair_policy(speaker_id: str, interlocutor_id: str | None) -> PairPolicy | None:
        if not interlocutor_id or speaker_id == interlocutor_id:
            return None
        return PAIR_POLICIES.get(frozenset((speaker_id, interlocutor_id)))

    def choose(
        self,
        *,
        speaker_id: str,
        interlocutor_id: str | None,
        seed: str,
    ) -> RhetoricalDecision:
        weights = self.weights_for(speaker_id, interlocutor_id)
        digest = hashlib.sha256(seed.encode("utf-8")).digest()
        rng = random.Random(int.from_bytes(digest[:8], "big"))
        movement = rng.choices(MOVEMENTS, weights=[weights[item] for item in MOVEMENTS], k=1)[0]
        pair = self.pair_policy(speaker_id, interlocutor_id)
        relationship = (
            pair.label
            if pair
            else (
                f"perfil {CHARACTER_PROFILES.get(speaker_id, 'equilibrado')}"
                if interlocutor_id
                else "abertura dirigida ao tema do usuário"
            )
        )
        guidance = MOVEMENT_GUIDANCE[movement]
        if pair:
            guidance = f"{pair.guidance} {guidance}"
        return RhetoricalDecision(
            movement=movement,
            weights=dict(weights),
            relationship=relationship,
            guidance=guidance,
            strict_tension=bool(pair and pair.strict_tension),
        )

    @staticmethod
    def stance_conflict(decision: RhetoricalDecision, stance: str) -> str | None:
        """Impede que o modelo ignore o movimento ponderado pelo orquestrador."""
        normalized = str(getattr(stance, "value", stance))
        if normalized != decision.movement:
            return (
                f"a relação '{decision.relationship}' pediu {decision.movement}, "
                f"mas a resposta declarou {normalized}"
            )
        return None

    @staticmethod
    def speech_conflict(
        decision: RhetoricalDecision,
        speech: str,
        *,
        is_opening_turn: bool = False,
    ) -> str | None:
        """Detecta quando a frase contradiz a postura declarada no JSON.

        Modelos pequenos às vezes aprendem a copiar ``stance`` do prompt sem
        realizar esse movimento no texto. O detector é deliberadamente
        conservador: só usa marcadores explícitos de concordância e
        discordância, evitando tentar classificar toda a semântica por regras.
        """
        normalized = _normalize_for_polarity(speech)
        # A polaridade relevante aparece normalmente na abertura da fala. O
        # recorte evita interpretar como adesão uma expressão citada apenas no
        # desenvolvimento de um argumento mais longo.
        opening = " ".join(normalized.split()[:24])
        agreement_scope = re.sub(
            r"\bnao\s+(?:concordo|concordaria|aceito|compartilho)\b",
            "",
            opening,
        )
        disagreement_scope = re.sub(
            r"\bnao\s+(?:discordo|discordaria|contesto|rejeito)\b",
            "",
            opening,
        )
        explicit_agreement = bool(
            _EXPLICIT_AGREEMENT_RE.search(agreement_scope)
            or re.search(r"\bnao\s+(?:discordo|discordaria|contesto)\b", opening)
        )
        explicit_disagreement = bool(
            _EXPLICIT_DISAGREEMENT_RE.search(disagreement_scope)
            or re.search(r"\bnao\s+(?:concordo|concordaria|aceito|compartilho)\b", opening)
        )
        qualified_tension = bool(_QUALIFIED_TENSION_RE.search(normalized))
        question_count = speech.count("?")

        if is_opening_turn and (explicit_agreement or explicit_disagreement):
            return (
                "a primeira fala deve responder ao tema diretamente, sem simular "
                "concordância ou discordância com um interlocutor anterior"
            )

        if decision.movement == "pergunta" and question_count != 1:
            return "o movimento pergunta precisa realizar exatamente uma pergunta no texto"
        if question_count > 1:
            return "a fala contém mais de uma pergunta"

        if decision.movement in {"discordancia", "provocacao"}:
            if explicit_agreement and not explicit_disagreement:
                return (
                    f"o movimento {decision.movement} foi declarado, mas o texto "
                    "expressa concordância explícita"
                )
        elif decision.movement == "concordancia":
            if explicit_disagreement and not explicit_agreement:
                return (
                    "o movimento concordancia foi declarado, mas o texto expressa "
                    "discordância explícita"
                )

        # Nas oposições fortes, os raros 2–5% de concordância representam uma
        # convergência estreita, não a dissolução da diferença entre visões.
        if (
            decision.strict_tension
            and decision.movement == "concordancia"
            and explicit_agreement
            and not qualified_tension
        ):
            return (
                "a concordância rara desta oposição precisa ser limitada por uma "
                "ressalva ou diferença de fundamento"
            )
        return None
