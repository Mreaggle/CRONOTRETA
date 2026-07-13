"""Composição compacta e determinística do contexto de cada agente."""

from __future__ import annotations

import json
import math
import re
from typing import Any, Mapping, Sequence

from ..models import ContextSnapshot
from ..schemas import Character


COMMON_AGENT_RULES = """Você participa de um diálogo filosófico procedural em português brasileiro.

Você é uma interpretação ficcional e literária do personagem indicado. Não afirme ser literalmente a entidade ou pessoa histórica real.

Responda ao tema e às ideias efetivamente presentes no contexto. Não faça uma palestra isolada.
Mantenha cada fala ancorada na mensagem inicial do usuário: responda à ideia, dúvida ou proposição central, usando termos do tema ou expressões semanticamente próximas.
Revise mentalmente o TEMA_ORIGINAL a cada resposta; avance sem perder o eixo.
Na primeira fala, responda diretamente ao tema proposto pelo usuário. Como ainda não existe interlocutor anterior, não abra com concordância, discordância, referência a “essa fala” ou atribuição do tipo “como alguém disse”.
Toda fala depois da primeira deve transformar o argumento mais recente sem abandonar o TEMA_ORIGINAL: identifique sua ideia central e acrescente uma consequência, distinção, objeção, causa, exemplo ou pergunta nova. Apenas trocar algumas palavras, ecoar a conclusão ou dizer que concorda não é resposta.
Preserve literalmente as relações factuais do tema: quem agiu, quem sofreu a ação e em qual evento. Não troque vencedor e derrotado nem transforme “A perdeu para B” em derrota de ambos.
Quando o tema depender de fatos que não aparecem no contexto, não invente placar, data, escalação, declaração ou causa. Explicite a incerteza brevemente e raciocine de forma condicional sobre o que precisaria ser verificado.
Use traços autorais do personagem como método de pensamento, não como fantasia decorativa: uma metáfora, analogia, imagem histórica/mitológica comum ou termo cultural só deve aparecer se mover o argumento.
Varie a construção inicial e o marcador lexical em relação às falas recentes. Não transforme um marcador em bordão.

Sua resposta deve:
- ter no máximo 260 caracteres;
- ter entre 1 e 3 frases;
- ocupar aproximadamente 2 ou 3 linhas na interface;
- apresentar somente uma ideia central;
- ser clara e adequada para leitura em voz alta;
- concordar, discordar, refinar, questionar ou sintetizar algo;
- referenciar pelo nome outro participante quando isso for natural;
- deixar espaço para que outro agente responda.
- soar inequivocamente como o personagem indicado, seguindo seu contrato de voz;
- empregar ao menos um traço do seu léxico ou método, sem bordão ou caricatura.
- quando natural, usar no máximo uma imagem, analogia ou exemplo curto ligado ao personagem;

Não use:
- listas;
- títulos;
- Markdown;
- emojis;
- rubricas;
- ações entre asteriscos;
- citações inventadas;
- versículos ou trechos falsamente atribuídos;
- introduções como “Como IA”;
- explicações sobre o prompt;
- discurso excessivamente formal;
- conclusão definitiva de todo o debate;
- mais de uma pergunta.

Não repita argumentos já registrados no campo EVITAR_REPETIÇÃO.
Não fuja para abstrações genéricas quando o TEMA_ORIGINAL contiver uma dúvida, fato, objeto, confronto ou proposição específica.
Não copie uma sequência de seis ou mais palavras de qualquer fala anterior.
Não repita o mesmo começo de frase usado por outro participante ou pelo próprio personagem.
Não comece por “Concordo” ou “Discordo” sem formular imediatamente uma contribuição nova.
Não invente algo que outro personagem não falou.
Não escreva o nome do próprio personagem antes da fala.
Retorne exclusivamente o objeto JSON solicitado."""


def estimate_tokens(value: str) -> int:
    return math.ceil(len(value) / 3.5)


def topic_terms(topic: str, *, limit: int = 10) -> list[str]:
    stopwords = {
        "a", "ao", "aos", "as", "como", "com", "da", "das", "de", "do", "dos",
        "e", "em", "entre", "essa", "esse", "esta", "este", "eu", "o", "os",
        "para", "por", "qual", "quais", "que", "se", "sobre", "um", "uma",
    }
    terms: list[str] = []
    for raw in re.findall(r"[\wÀ-ÿ]{3,}", topic.casefold(), flags=re.UNICODE):
        if raw in stopwords or raw in terms:
            continue
        terms.append(raw)
        if len(terms) >= limit:
            break
    return terms


def topic_focus(topic: str, *, limit: int = 80) -> str:
    """Extrai uma âncora natural curta do tema, sem virar saco de palavras.

    O fallback local precisa falar como humano. "nação e estados" é tecnicamente
    derivado do tema, mas soa mecânico; esta função preserva blocos úteis como
    "Estados Unidos", "soberba" ou "queda" para as frases emergenciais.
    """
    cleaned = re.sub(r"\s+", " ", topic.strip(" \t\r\n?.!;:"))
    if not cleaned:
        return "o tema"
    clauses = [
        part.strip(" ,;:-")
        for part in re.split(r"[?!.;]|,\s*(?:e|mas|porém|pois)\b", cleaned)
        if part.strip(" ,;:-")
    ]
    preferred = next(
        (
            part
            for part in clauses
            if re.search(
                r"\b(Estados Unidos|soberba|queda|verdade|existência|demônios|consciência|livre-arbítrio)\b",
                part,
                re.IGNORECASE,
            )
        ),
        clauses[0] if clauses else cleaned,
    )
    preferred = re.sub(
        r"^(?:por que|porque|como|qual|quais|o que|a|o|os|as|um|uma)\s+",
        "",
        preferred,
        flags=re.IGNORECASE,
    ).strip(" ,;:-")
    if len(preferred) <= limit:
        return preferred or "o tema"
    shortened = preferred[:limit].rsplit(" ", 1)[0].strip(" ,;:-")
    return shortened or preferred[:limit].strip()


def _character_value(character: Character | Mapping[str, Any], key: str, default: Any = "") -> Any:
    if isinstance(character, Mapping):
        return character.get(key, default)
    return getattr(character, key, default)


class PromptBuilder:
    def __init__(self, num_ctx: int = 8192, reserved_output_tokens: int = 700) -> None:
        self.num_ctx = num_ctx
        self.reserved_output_tokens = reserved_output_tokens
        self.instruction_overhead_tokens = 80

    @property
    def input_budget(self) -> int:
        return max(1000, self.num_ctx - self.reserved_output_tokens)

    def build(
        self,
        *,
        character: Character | Mapping[str, Any],
        topic: str,
        summary: Mapping[str, Any] | str | None = None,
        recent_turns: Sequence[Mapping[str, Any]] = (),
        claims_by_agent: Mapping[str, str] | None = None,
        open_questions: Sequence[str] = (),
        avoid_repetition: Sequence[str] = (),
        movement: str = "nuance",
        priority_interlocutor: str | None = None,
        relationship_guidance: Mapping[str, Any] | None = None,
        recent_intervention: str | None = None,
        force_direct_reference: bool = False,
        max_speech_chars: int = 260,
    ) -> list[dict[str, str]]:
        identity = _character_value(character, "name")
        agent_prompt = _character_value(character, "agent_prompt")
        argumentative_style = _character_value(character, "argumentative_style")
        voice_signature = _character_value(
            character, "voice_signature", "Tom autoral, claro e responsivo ao interlocutor."
        )
        speech_rhythm = _character_value(
            character, "speech_rhythm", "Uma ideia central em frases curtas, sem bordões repetidos."
        )
        rhetorical_moves = _character_value(character, "rhetorical_moves", [])
        lexical_markers = _character_value(character, "lexical_markers", [])
        preferred = _character_value(character, "preferred_concepts", [])
        avoid = _character_value(character, "avoid", [])
        focus_index = len(recent_turns)
        focused_move = (
            rhetorical_moves[focus_index % len(rhetorical_moves)]
            if rhetorical_moves
            else argumentative_style
        )
        focused_marker = (
            lexical_markers[focus_index % len(lexical_markers)]
            if lexical_markers
            else ""
        )
        system = (
            f"{COMMON_AGENT_RULES}\n\nPERSONAGEM: {identity}\n"
            f"VISÃO E PERSONALIDADE: {agent_prompt}\n"
            f"MÉTODO ARGUMENTATIVO: {argumentative_style}\n"
            f"ASSINATURA DE VOZ: {voice_signature}\n"
            f"RITMO E SINTAXE: {speech_rhythm}\n"
            f"MOVIMENTOS PRÓPRIOS: {', '.join(rhetorical_moves)}\n"
            f"LÉXICO CARACTERÍSTICO: {', '.join(lexical_markers)}\n"
            f"CONCEITOS PREFERIDOS: {', '.join(preferred)}\n"
            f"EVITAR COMO PERSONAGEM: {', '.join(avoid)}"
        )
        recent = list(recent_turns)[-12:]
        compact_recent = [self._compact_turn(turn) for turn in recent]
        is_opening_turn = not compact_recent
        payload = {
            "TEMA_ORIGINAL": topic,
            "FOCO_NATURAL_DO_TEMA": topic_focus(topic),
            "TERMOS_DO_TEMA": topic_terms(topic),
            "REVISAO_DO_TEMA_A_CADA_FALA": "Reaja ao interlocutor sem perder o eixo central do usuário.",
            "RESUMO_ACUMULADO": summary or {},
            "ULTIMAS_FALAS": compact_recent,
            "ARGUMENTO_RECENTE_OBRIGATORIO": compact_recent[-1] if compact_recent else None,
            "EH_PRIMEIRA_FALA": is_opening_turn,
            "POSICOES_POR_AGENTE": dict(claims_by_agent or {}),
            "QUESTOES_EM_ABERTO": list(open_questions),
            "EVITAR_REPETICAO": list(avoid_repetition)[-12:],
            "MOVIMENTO_RETORICO": movement,
            "INTERLOCUTOR_PRIORITARIO": priority_interlocutor,
            "ORIENTACAO_RELACIONAL": dict(relationship_guidance or {}),
            "INTERVENCAO_RECENTE_DO_USUARIO": recent_intervention,
            "REFERENCIA_DIRETA_SOLICITADA": force_direct_reference,
            "LIMITE_ATUAL_DE_CARACTERES": min(260, max(80, max_speech_chars)),
            "FOCO_AUTORAL_OBRIGATORIO": {
                "personagem": identity,
                "movimento_proprio": focused_move,
                "marcador_lexical": focused_marker,
                "conceito_ou_imagem": preferred[focus_index % len(preferred)] if preferred else "",
                "regra": "Aplique este movimento e torne o marcador ou conceito perceptível na fala, sem explicar o contrato. Se usar imagem cultural, use só uma e faça-a servir ao argumento.",
            },
        }
        payload = self._fit_budget(system, payload)
        user = (
            "Produza o próximo turno usando estritamente o contexto abaixo. "
            "A fala deve permanecer ligada ao TEMA_ORIGINAL e reutilizar ao menos um termo de TERMOS_DO_TEMA, ou uma variação muito próxima, quando isso couber naturalmente. "
            "Aplique REVISAO_DO_TEMA_A_CADA_FALA: reaja de modo natural, procedural e dinâmico sem perder o tema. "
            "Se EH_PRIMEIRA_FALA for verdadeiro, responda diretamente à pergunta do usuário: não concorde nem discorde de fala ou pessoa anterior, não finja continuidade e não use referências conversacionais retrospectivas. "
            "Se ARGUMENTO_RECENTE_OBRIGATORIO não for nulo, responda à ideia dele com contribuição inédita e reconhecível pelo seu contrato de voz, mas conecte a resposta à dúvida ou proposição central do usuário; não a parafraseie. "
            "FOCO_AUTORAL_OBRIGATORIO deve aparecer no raciocínio e no vocabulário da fala; evite repetir o mesmo começo, imagem ou marcador já usado nas ULTIMAS_FALAS. "
            "Cumpra ORIENTACAO_RELACIONAL sem inventar conflito. "
            "A intervenção do usuário tem prioridade sobre falas ainda não reproduzidas.\n"
            + json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        )
        return [{"role": "system", "content": system}, {"role": "user", "content": user}]

    def build_messages(self, **kwargs: Any) -> list[dict[str, str]]:
        return self.build(**kwargs)

    def from_snapshot(
        self,
        character: Character | Mapping[str, Any],
        snapshot: ContextSnapshot,
        *,
        movement: str,
        priority_interlocutor: str | None = None,
        relationship_guidance: Mapping[str, Any] | None = None,
        force_direct_reference: bool = False,
        max_speech_chars: int = 260,
    ) -> list[dict[str, str]]:
        return self.build(
            character=character,
            topic=snapshot.topic,
            summary=snapshot.summary,
            recent_turns=snapshot.recent_turns,
            claims_by_agent=snapshot.claims_by_agent,
            open_questions=snapshot.open_questions,
            avoid_repetition=snapshot.avoid_repetition,
            movement=movement,
            priority_interlocutor=priority_interlocutor,
            relationship_guidance=relationship_guidance,
            recent_intervention=snapshot.interventions[-1] if snapshot.interventions else None,
            force_direct_reference=force_direct_reference,
            max_speech_chars=max_speech_chars,
        )

    @staticmethod
    def _compact_turn(turn: Mapping[str, Any]) -> dict[str, Any]:
        return {
            "id": str(turn.get("id", "")),
            "speaker": str(turn.get("speaker_name") or turn.get("speaker_id") or ""),
            "speech": str(turn.get("speech", ""))[:260],
            "stance": str(turn.get("stance", "")),
        }

    def _fit_budget(self, system: str, payload: dict[str, Any]) -> dict[str, Any]:
        minimum_recent = 6
        while (
            estimate_tokens(system + json.dumps(payload, ensure_ascii=False))
            + self.instruction_overhead_tokens
            > self.input_budget
        ):
            before = len(json.dumps(payload, ensure_ascii=False))
            recent = payload["ULTIMAS_FALAS"]
            if len(recent) > minimum_recent:
                recent.pop(0)
                continue
            avoid = payload["EVITAR_REPETICAO"]
            if len(avoid) > 4:
                avoid.pop(0)
                continue
            questions = payload["QUESTOES_EM_ABERTO"]
            if len(questions) > 3:
                questions.pop()
                continue
            summary = payload["RESUMO_ACUMULADO"]
            if isinstance(summary, dict) and summary:
                compact = {
                    key: value for key, value in summary.items() if key in {"thesis", "claims_by_agent"}
                }
                thesis = str(compact.get("thesis", ""))
                claims = dict(compact.get("claims_by_agent", {})) if isinstance(compact.get("claims_by_agent"), dict) else {}
                compact = {
                    "thesis": thesis[: max(80, len(thesis) // 2)] if len(thesis) > 80 else thesis,
                    "claims_by_agent": {
                        str(key): str(value)[:160] for key, value in list(claims.items())[:4]
                    },
                }
                if compact == summary:
                    compact = {}
                payload["RESUMO_ACUMULADO"] = compact
                continue
            if isinstance(summary, str) and len(summary) > 500:
                payload["RESUMO_ACUMULADO"] = summary[:500]
                continue
            positions = payload["POSICOES_POR_AGENTE"]
            if isinstance(positions, dict) and positions:
                key = next(iter(positions))
                positions.pop(key)
                continue
            topic = str(payload["TEMA_ORIGINAL"])
            if len(topic) > 120:
                payload["TEMA_ORIGINAL"] = topic[: max(120, len(topic) // 2)]
                continue
            if len(recent) >= minimum_recent and any(
                len(str(turn.get("speech", ""))) > 140 for turn in recent
            ):
                for turn in recent:
                    speech = str(turn.get("speech", ""))
                    if len(speech) > 140:
                        turn["speech"] = speech[:140].rsplit(" ", 1)[0].rstrip(" ,;:")
                continue
            if len(recent) > 1:
                recent.pop(0)
                continue
            if avoid:
                avoid.pop(0)
                continue
            if questions:
                questions.pop()
                continue
            intervention = payload.get("INTERVENCAO_RECENTE_DO_USUARIO")
            if isinstance(intervention, str) and len(intervention) > 120:
                payload["INTERVENCAO_RECENTE_DO_USUARIO"] = intervention[: max(120, len(intervention) // 2)]
                continue
            # O prompt de sistema sozinho pode exceder janelas artificiais de teste.
            # Nesse caso não há mais conteúdo conversacional descartável.
            if len(json.dumps(payload, ensure_ascii=False)) >= before:
                break
            break
        return payload
