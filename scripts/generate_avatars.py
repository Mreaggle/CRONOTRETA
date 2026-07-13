#!/usr/bin/env python3
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover - ambiente mínimo sem dotenv
    load_dotenv = None

from app.services.avatar_generator import AvatarConfig, AvatarGenerator
from app.services.image_provider import OpenAIKeyNotConfigured
from app.services.openai_image_provider import OpenAIImageProvider


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Gera avatares pixel art para personagens do CRONOTRETA.")
    parser.add_argument("--character", help="ID do personagem a gerar.")
    parser.add_argument("--all", action="store_true", help="Considera todos os personagens.")
    parser.add_argument("--missing", action="store_true", help="Gera apenas avatares ausentes. É o padrão.")
    parser.add_argument("--force", action="store_true", help="Regenera mesmo quando o arquivo já existe.")
    parser.add_argument("--dry-run", action="store_true", help="Mostra o plano sem chamada paga.")
    parser.add_argument("--yes", action="store_true", help="Não pedir confirmação.")
    parser.add_argument("--max-images", type=int, help="Limite máximo de imagens neste lote.")
    parser.add_argument("--zip", action="store_true", help="Cria ZIP com versões 64/128/256 após o lote.")
    parser.add_argument("--output-dir", type=Path, help="Diretório raiz de saída dos avatares.")
    parser.add_argument("--model", help="Modelo de imagem OpenAI.")
    parser.add_argument("--quality", help="Qualidade da imagem.")
    return parser.parse_args()


def confirm(args: argparse.Namespace, count: int, skipped: int, config: AvatarConfig) -> bool:
    print(f"{count} personagens serão gerados.")
    print(f"Modelo: {config.model}")
    print(f"Qualidade: {config.quality}")
    print(f"Resolução: {config.size}")
    print(f"Imagens existentes ignoradas: {skipped}")
    if args.dry_run:
        print("Modo dry-run: nenhuma chamada paga será feita.")
        return True
    if args.yes:
        return True
    if args.force:
        print("Atenção: --force pode sobrescrever imagens existentes e gerar novo custo.")
    answer = input("Continuar? [s/N] ").strip().lower()
    return answer in {"s", "sim", "y", "yes"}


def main() -> int:
    if load_dotenv:
        load_dotenv(ROOT / ".env")
    args = parse_args()
    config = AvatarConfig.from_env(
        output_root=args.output_dir,
        model=args.model,
        quality=args.quality,
        max_images=args.max_images,
    )
    provider = None
    generator: AvatarGenerator
    if args.dry_run:
        class DryProvider:
            def generate(self, request):  # pragma: no cover
                raise AssertionError("dry-run não deve chamar provider")
        provider = DryProvider()
    else:
        try:
            provider = OpenAIImageProvider()
        except OpenAIKeyNotConfigured:
            print("OPENAI_API_KEY_NOT_CONFIGURED: defina OPENAI_API_KEY no backend ou use --dry-run.", file=sys.stderr)
            return 2
    generator = AvatarGenerator(provider=provider, config=config)
    try:
        selected, skipped = generator.select(
            character_id=args.character,
            all_characters=args.all,
            missing=True if not args.all else args.missing,
            force=args.force,
            max_images=args.max_images,
        )
    except KeyError as exc:
        print(f"Personagem não encontrado: {exc.args[0]}", file=sys.stderr)
        return 1
    if not selected:
        print("Nenhum avatar pendente.")
        return 0
    if len(selected) > config.max_batch and not args.yes:
        print(f"O lote excede AVATAR_MAX_BATCH={config.max_batch}. Use --max-images ou --yes se tiver certeza.", file=sys.stderr)
        return 1
    if not confirm(args, len(selected), skipped, config):
        print("Cancelado.")
        return 1
    results, archive = generator.generate_many(selected, force=args.force, dry_run=args.dry_run, make_zip=args.zip)
    totals = {"completed": 0, "failed": 0, "skipped": 0, "dry_run": 0}
    for result in results:
        totals[result.status] = totals.get(result.status, 0) + 1
        print(f"{result.character_id}: {result.status}{' - ' + result.message if result.message else ''}")
    print(
        "Relatório: "
        f"sucesso={totals.get('completed', 0)} "
        f"falha={totals.get('failed', 0)} "
        f"ignorado={totals.get('skipped', 0)} "
        f"dry_run={totals.get('dry_run', 0)}"
    )
    if archive:
        print(f"ZIP: {archive}")
    return 0 if not totals.get("failed") else 1


if __name__ == "__main__":
    raise SystemExit(main())
