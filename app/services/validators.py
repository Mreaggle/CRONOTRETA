"""Validação, reparo conservador e detecção lexical de repetição."""

from __future__ import annotations

import ast
import json
import re
import unicodedata
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any, Iterable

from pydantic import ValidationError as PydanticValidationError

from ..schemas import GeneratedSpeech


THINK_RE = re.compile(r"<think\b[^>]*>.*?</think\s*>", re.IGNORECASE | re.DOTALL)
CODE_FENCE_RE = re.compile(r"^\s*```(?:json)?\s*|\s*```\s*$", re.IGNORECASE)
URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)
LIST_RE = re.compile(r"(?m)^\s*(?:[-*+]\s+|\d+[.)]\s+)")
MARKDOWN_RE = re.compile(r"(?:\*\*|__|~~|`|^\s*#{1,6}\s|\[[^]]+\]\([^)]+\))", re.MULTILINE)
WORD_RE = re.compile(r"[\wÀ-ÿ]+", re.UNICODE)
EMOJI_RE = re.compile(
    "["
    "\U0001F000-\U0001FAFF"
    "\U00002600-\U000027BF"
    "\U0000FE00-\U0000FE0F"
    "]+",
    re.UNICODE,
)
STRUCTURED_META_RE = re.compile(
    r"(?:^\s*[\[{]|[\"']?(?:speech|stance|movement|speaker)[\"']?\s*:)",
    re.IGNORECASE,
)
OPENING_FALSE_ANCHOR_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"^\s*(?:(?:tamb[eé]m|eu|n[aã]o)\s+)?(?:concordo|discordo|concordaria|discordaria)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"^\s*(?:em\s+)?(?:concord[aâ]ncia|discord[aâ]ncia)\s+(?:com|a)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"^\s*(?:como|conforme|segundo)\s+(?:j[aá]\s+)?(?:foi\s+dito\b|[^,.;:!?]{1,60}\s+(?:disse|afirmou|observou|argumentou)\b)",
        re.IGNORECASE,
    ),
    re.compile(
        r"^\s*(?:(?:essa|esta|tal|a|o)\s+(?:fala|ideia|posi[cç][aã]o|opini[aã]o|afirma[cç][aã]o|premissa|argumento)|(?:o|meu)\s+interlocutor|(?:a|o|na|no)\s+(?:fala|ideia|posi[cç][aã]o|argumento)\s+anterior)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"^\s*(?:retomando|respondendo|quanto)\s+(?:ao|o|a|à)?\s*(?:que\s+)?(?:foi\s+dito|[^,.;:!?]{1,60}\s+disse)\b",
        re.IGNORECASE,
    ),
)


@dataclass(slots=True)
class ValidationResult:
    valid: bool
    value: GeneratedSpeech | None = None
    errors: list[str] = field(default_factory=list)
    repaired: bool = False
    raw_data: dict[str, Any] | None = None


def strip_think_blocks(text: str) -> str:
    """Remove raciocínio interno mesmo quando aparece antes do JSON."""
    previous = text
    while True:
        cleaned = THINK_RE.sub("", previous)
        if cleaned == previous:
            break
        previous = cleaned
    # Também remove um bloco não fechado, evitando que ele seja logado/reproduzido.
    cleaned = re.sub(r"<think\b[^>]*>.*$", "", cleaned, flags=re.IGNORECASE | re.DOTALL)
    return cleaned.strip()


def strip_code_fences(text: str) -> str:
    return CODE_FENCE_RE.sub("", text.strip()).strip()


def normalize_text(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    no_marks = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return " ".join(WORD_RE.findall(no_marks))


def lexical_similarity(left: str, right: str) -> float:
    """Combina Jaccard de palavras e similaridade sequencial, sem embeddings."""
    left_norm, right_norm = normalize_text(left), normalize_text(right)
    if not left_norm or not right_norm:
        return 0.0
    left_words, right_words = set(left_norm.split()), set(right_norm.split())
    union = left_words | right_words
    jaccard = len(left_words & right_words) / len(union) if union else 0.0
    sequence = SequenceMatcher(None, left_norm, right_norm).ratio()
    return max(jaccard, (jaccard + sequence) / 2)


def is_near_duplicate(text: str, previous: Iterable[str], threshold: float = 0.65) -> bool:
    return any(
        lexical_similarity(text, candidate) >= threshold
        or _copied_phrase_ratio(text, candidate) >= 0.65
        for candidate in previous
        if candidate
    )


def _copied_phrase_ratio(left: str, right: str, ngram_size: int = 3) -> float:
    """Detecta uma frase copiada dentro de uma resposta maior.

    A similaridade global pode ficar artificialmente baixa quando o modelo
    acrescenta uma introdução a uma sentença reproduzida literalmente. Trigramas
    mantêm este teste leve e evitam marcar como cópia uma coincidência isolada.
    """
    left_words = normalize_text(left).split()
    right_words = normalize_text(right).split()
    if min(len(left_words), len(right_words)) < 6:
        return 0.0

    def ngrams(words: list[str]) -> set[tuple[str, ...]]:
        return {
            tuple(words[index : index + ngram_size])
            for index in range(len(words) - ngram_size + 1)
        }

    left_ngrams = ngrams(left_words)
    right_ngrams = ngrams(right_words)
    smaller = min(len(left_ngrams), len(right_ngrams))
    return len(left_ngrams & right_ngrams) / smaller if smaller else 0.0


def sentence_count(text: str) -> int:
    terminal = re.findall(r"[.!?]+(?=\s|$)", text.strip())
    return max(1, len(terminal)) if text.strip() else 0


def uses_personality_marker(text: str, markers: Iterable[str]) -> bool:
    normalized = f" {normalize_text(text)} "
    candidates = [normalize_text(str(marker)) for marker in markers if str(marker).strip()]
    return not candidates or any(f" {marker} " in normalized for marker in candidates if marker)


def remove_speaker_prefix(text: str, speaker_name: str) -> tuple[str, bool]:
    pattern = re.compile(
        rf"^\s*{re.escape(speaker_name)}(?:\s*(?::|—|–|-)\s*|\s+)",
        re.IGNORECASE,
    )
    cleaned, count = pattern.subn("", text, count=1)
    if count and cleaned:
        cleaned = cleaned[0].upper() + cleaned[1:]
    return cleaned.strip(), bool(count)


def remove_wrapping_quote_noise(text: str) -> tuple[str, bool]:
    """Remove aspas soltas produzidas por serialização quebrada do modelo."""
    cleaned = text.strip()
    updated = re.sub(r"^[\"'“”‘’]{1,3}\s*", "", cleaned)
    updated = re.sub(r"\s*[\"'“”‘’]{1,3}\s*[,;]?\s*$", "", updated)
    return updated.strip(), updated.strip() != cleaned


def truncate_at_punctuation(text: str, limit: int = 260) -> str:
    text = " ".join(text.split()).strip()
    if len(text) <= limit:
        return text
    prefix = text[: limit + 1]
    matches = list(re.finditer(r"[.!?;:](?=\s|$)", prefix))
    if matches:
        return prefix[: matches[-1].end()].strip()
    safe = text[:limit].rsplit(" ", 1)[0].rstrip(" ,;:-")
    return safe or text[:limit].rstrip()


def clean_fallback_speech(text: str, speaker_name: str = "", limit: int = 260) -> str:
    cleaned = strip_code_fences(strip_think_blocks(text))
    if speaker_name:
        cleaned, _ = remove_speaker_prefix(cleaned, speaker_name)
    cleaned, _ = remove_wrapping_quote_noise(cleaned)
    cleaned = URL_RE.sub("", cleaned)
    cleaned = MARKDOWN_RE.sub("", cleaned)
    cleaned = LIST_RE.sub("", cleaned)
    cleaned = EMOJI_RE.sub("", cleaned)
    cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", cleaned)
    cleaned = re.sub(r"([.!?])\s*[,;:]+(?=\s|$)", r"\1", cleaned)
    # Preserve separação natural ao remover URLs; só normalize espaços quando
    # for realmente necessário truncar uma resposta longa.
    return cleaned.strip() if len(cleaned.strip()) <= limit else truncate_at_punctuation(cleaned, limit)


def polish_speech_text(text: str) -> tuple[str, bool]:
    """Corrige ruídos mecânicos comuns sem reescrever o argumento.

    Modelos pequenos e reparos emergenciais podem entregar pequenas falhas que
    soam muito artificiais em TTS. Esta etapa é conservadora: remove pontuação
    duplicada, corrige nomes frequentes e separa palavras coladas óbvias.
    """
    original = text
    replacements = {
        "Sócratas": "Sócrates",
        "compaixãodeu-se": "compaixão deu-se",
        "unída": "unida",
        "perguntar,": "perguntas,",
    }
    for wrong, right in replacements.items():
        text = text.replace(wrong, right)
    text = re.sub(r"\s+([,.!?;:])", r"\1", text)
    text = re.sub(r"([.!?]){2,}", r"\1", text)
    text = re.sub(r"\.\s*\.", ".", text)
    text = re.sub(r"\s{2,}", " ", text).strip()
    return text, text != original


def speech_has_forbidden_content(text: str) -> bool:
    return bool(EMOJI_RE.search(text) or STRUCTURED_META_RE.search(text))


def has_false_opening_anchor(
    text: str,
    participant_names: Iterable[str] = (),
) -> bool:
    """Detecta uma primeira fala que inventa um turno ou interlocutor anterior."""
    cleaned, _ = remove_wrapping_quote_noise(text)
    if any(pattern.search(cleaned) for pattern in OPENING_FALSE_ANCHOR_PATTERNS):
        return True
    return any(
        re.search(
            rf"^\s*(?:(?:como|conforme|segundo)\s+(?:o\s+que\s+)?{re.escape(name)}\b|"
            rf"(?:a|o)\s+(?:fala|ideia|posi[cç][aã]o|argumento)\s+(?:de|do|da)\s+{re.escape(name)}\b)",
            cleaned,
            re.IGNORECASE,
        )
        for name in participant_names
        if str(name).strip()
    )


def normalize_addressed_turn_id(value: Any) -> str | None:
    """Converte sentinelas textuais comuns de modelos pequenos para ``None``."""
    if value is None:
        return None
    text = str(value).strip()
    normalized = normalize_text(text)
    if normalized in {
        "",
        "null",
        "none",
        "nenhum",
        "nenhuma",
        "n a",
        "nao se aplica",
        "sem turno",
        "sem turno anterior",
    }:
        return None
    return text


def extract_speech_value(raw: str) -> str:
    cleaned = strip_code_fences(strip_think_blocks(raw))
    try:
        candidate = ast.literal_eval(cleaned)
        if isinstance(candidate, dict) and isinstance(candidate.get("speech"), str):
            return str(candidate["speech"])
    except (SyntaxError, ValueError):
        pass
    match = re.search(r'"speech"\s*:\s*("(?:\\.|[^"\\])*")', cleaned, re.DOTALL)
    if match:
        try:
            value = json.loads(match.group(1))
            return value if isinstance(value, str) else ""
        except json.JSONDecodeError:
            pass
    # Alguns modelos pequenos encerram o objeto antes de fechar todas as
    # aspas. Recupere somente o valor textual de speech, nunca o objeto todo.
    match = re.search(
        r"[\"']speech[\"']?\s*:\s*([\"'])(.*?)(?:\1\s*,\s*[\"']?"
        r"(?:stance|references|addressed_turn_id|keywords)[\"']?\s*:|$)",
        cleaned,
        re.IGNORECASE | re.DOTALL,
    )
    if match:
        return match.group(2).rstrip(" \t\r\n,}]")
    return ""


def parse_json_object(raw: str | dict[str, Any]) -> dict[str, Any]:
    if isinstance(raw, dict):
        return dict(raw)
    cleaned = strip_code_fences(strip_think_blocks(raw))
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        try:
            parsed = ast.literal_eval(cleaned)
        except (SyntaxError, ValueError):
            parsed = None
        if isinstance(parsed, dict):
            return dict(parsed)
        start, end = cleaned.find("{"), cleaned.rfind("}")
        if start < 0 or end <= start:
            raise ValueError("A resposta não contém um objeto JSON") from None
        try:
            parsed = json.loads(cleaned[start : end + 1])
        except json.JSONDecodeError as exc:
            raise ValueError(f"JSON inválido: {exc.msg}") from None
    if not isinstance(parsed, dict):
        raise ValueError("A resposta JSON deve ser um objeto")
    return parsed


class ResponseValidator:
    def __init__(self, similarity_threshold: float = 0.65) -> None:
        self.similarity_threshold = similarity_threshold

    def validate(
        self,
        raw: str | dict[str, Any],
        *,
        speaker_name: str,
        participant_names: Iterable[str],
        recent_speeches: Iterable[str] = (),
        personality_markers: Iterable[str] = (),
        is_opening_turn: bool = False,
    ) -> ValidationResult:
        errors: list[str] = []
        try:
            data = parse_json_object(raw)
        except ValueError as exc:
            return ValidationResult(False, errors=[str(exc)])

        speech = str(data.get("speech", "")).strip()
        speech, prefix_removed = remove_speaker_prefix(speech, speaker_name)
        speech, quotes_removed = remove_wrapping_quote_noise(speech)
        speech, polished = polish_speech_text(speech)
        if prefix_removed or quotes_removed or polished:
            data["speech"] = speech
        data["addressed_turn_id"] = normalize_addressed_turn_id(
            data.get("addressed_turn_id")
        )
        opening_address_removed = bool(
            is_opening_turn and data["addressed_turn_id"] is not None
        )
        if opening_address_removed:
            # Não existe ID válido no primeiro turno. Modelos compactos tendem
            # a preencher todos os campos obrigatórios; canonizar este metadado
            # é seguro desde que o próprio texto não simule um interlocutor.
            data["addressed_turn_id"] = None
        if not speech:
            errors.append("speech está vazio")
        if len(speech) > 260:
            errors.append(f"speech possui {len(speech)} caracteres; máximo 260")
        count = sentence_count(speech)
        if count < 1 or count > 3:
            errors.append(f"speech possui {count} frases; esperado entre 1 e 3")
        if speech and not re.search(r"[.!?]\s*$", speech):
            errors.append("speech termina sem pontuação final")
        if LIST_RE.search(speech):
            errors.append("speech contém lista")
        if MARKDOWN_RE.search(speech):
            errors.append("speech contém Markdown")
        if EMOJI_RE.search(speech):
            errors.append("speech contém emoji")
        if STRUCTURED_META_RE.search(speech):
            errors.append("speech contém JSON ou metadados")
        if is_near_duplicate(speech, list(recent_speeches)[-12:], self.similarity_threshold):
            errors.append("speech repete quase integralmente uma fala recente")
        if speech and not uses_personality_marker(speech, personality_markers):
            errors.append(
                "speech não expressa nenhum marcador lexical exclusivo do personagem"
            )
        if is_opening_turn and has_false_opening_anchor(speech, participant_names):
            errors.append(
                "primeira fala simula concordância, discordância ou interlocutor anterior"
            )

        participant_lookup = {name.casefold(): name for name in participant_names}
        references = data.get("references", [])
        if not isinstance(references, list):
            errors.append("references deve ser uma lista")
        else:
            invalid = [ref for ref in references if str(ref).casefold() not in participant_lookup]
            if invalid:
                errors.append(f"references cita participantes inexistentes: {', '.join(map(str, invalid))}")
            else:
                data["references"] = [participant_lookup[str(ref).casefold()] for ref in references]
        if is_opening_turn and isinstance(references, list) and references:
            errors.append("primeira fala não pode referenciar participante como fala anterior")
        if errors:
            return ValidationResult(
                False,
                errors=errors,
                repaired=prefix_removed or quotes_removed or opening_address_removed,
                raw_data=data,
            )
        try:
            value = GeneratedSpeech.model_validate(data)
        except PydanticValidationError as exc:
            issues = [f"{'.'.join(map(str, item['loc']))}: {item['msg']}" for item in exc.errors()]
            return ValidationResult(
                False,
                errors=issues,
                repaired=prefix_removed or quotes_removed or opening_address_removed,
                raw_data=data,
            )
        return ValidationResult(
            True,
            value=value,
            repaired=prefix_removed or quotes_removed or opening_address_removed,
            raw_data=data,
        )

    def fallback(
        self,
        raw: str | dict[str, Any],
        *,
        speaker_name: str,
        participant_names: Iterable[str] = (),
        recent_speeches: Iterable[str] = (),
        personality_markers: Iterable[str] = (),
        is_opening_turn: bool = False,
    ) -> GeneratedSpeech:
        try:
            data = parse_json_object(raw)
            source = str(data.get("speech", ""))
        except ValueError:
            data = {}
            source = extract_speech_value(str(raw))
            if not source:
                unwrapped = strip_code_fences(strip_think_blocks(str(raw))).strip()
                if not STRUCTURED_META_RE.search(unwrapped) and not unwrapped.startswith(("{", "[")):
                    source = unwrapped
        speech = clean_fallback_speech(source, speaker_name)
        speech, _ = polish_speech_text(speech)
        data["addressed_turn_id"] = normalize_addressed_turn_id(
            data.get("addressed_turn_id")
        )
        if is_opening_turn:
            data["addressed_turn_id"] = None
        if len(speech) < 2 or speech_has_forbidden_content(speech):
            raise ValueError("Não foi possível extrair uma fala válida")
        if is_near_duplicate(
            speech,
            list(recent_speeches)[-12:],
            self.similarity_threshold,
        ):
            raise ValueError("A fala extraída repete uma fala recente")
        if not uses_personality_marker(speech, personality_markers):
            raise ValueError("A fala extraída não preserva a personalidade do personagem")
        if not re.search(r"[.!?]\s*$", speech):
            if len(speech) >= 260:
                speech = truncate_at_punctuation(speech, 259).rstrip()
            if not speech:
                raise ValueError("A fala extraída termina sem pontuação final")
            speech = speech.rstrip(" ,;:") + "."
        if is_opening_turn and has_false_opening_anchor(speech):
            raise ValueError("A primeira fala simula um interlocutor anterior")
        if is_opening_turn and data.get("references"):
            raise ValueError("A primeira fala referencia um participante anterior")
        allowed = {name.casefold(): name for name in participant_names}
        references = [
            allowed[str(item).casefold()]
            for item in data.get("references", [])
            if str(item).casefold() in allowed
        ][:3]
        stance = data.get("stance", "nuance")
        if stance not in {"concordancia", "discordancia", "nuance", "pergunta", "sintese", "provocacao"}:
            stance = "nuance"
        return GeneratedSpeech(
            speech=speech,
            stance=stance,
            references=references,
            addressed_turn_id=data["addressed_turn_id"],
            keywords=[str(item)[:60] for item in data.get("keywords", []) if str(item).strip()][:5],
        )


def validate_generated_speech(
    raw: str | dict[str, Any],
    speaker_name: str,
    participant_names: Iterable[str],
    recent_speeches: Iterable[str] = (),
) -> ValidationResult:
    return ResponseValidator().validate(
        raw,
        speaker_name=speaker_name,
        participant_names=participant_names,
        recent_speeches=recent_speeches,
    )
