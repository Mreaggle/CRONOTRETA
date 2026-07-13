# Guia para agentes de vibecoding

Este projeto mistura backend local, frontend sem build, geração de fala, geração opcional de avatares e um motor de diálogo com buffer. A regra principal é separar claramente apresentação, runtime e assets.

## Princípios

1. Preserve funcionalidade existente por padrão.
2. Faça mudanças pequenas, verificáveis e alinhadas ao pedido.
3. Não transforme ajustes visuais em refatorações de backend.
4. Não transforme ajustes de prompt em mudanças de API.
5. Não versionar artefatos locais ou segredos.
6. Sempre registrar validação real executada.

## Mapa rápido

| Área | Arquivos principais | Risco |
| --- | --- | --- |
| Frontend estático | `app/static/` | Quebrar seletores, eventos, autoscroll, player ou WebSocket |
| Motor de diálogo | `app/services/dialogue_engine.py` | Quebrar buffer, workers, fallback, timing e testes de integração |
| Validação de fala | `app/services/validators.py` | Loops, rejeição excessiva ou falas repetidas |
| Personagens | `app/data/characters.json` | Alterar personalidade, voz ou compatibilidade de schema |
| Avatares | `app/data/avatar_prompt.txt`, `app/services/avatar_*`, `scripts/generate_avatars.py` | Custo de API, vazamento de chave, sobrescrita de assets |
| Persistência | `app/services/database.py`, `runtime/` | Perder sessões ou quebrar histórico |

## Mudanças visuais

Permitido:

- CSS;
- textos exibidos ao usuário;
- classes visuais;
- marcação necessária para layout;
- rotação cosmética de frases;
- acessibilidade relacionada ao novo texto visual.

Proibido sem pedido explícito:

- endpoints;
- nomes de eventos;
- payloads WebSocket;
- IDs funcionais;
- `data-*` consumidos por JavaScript;
- cálculo de buffer;
- TTS;
- prompts de diálogo;
- persistência.

## Mudanças no motor

Antes de mexer no motor, identifique o comportamento observável que falha e escreva a hipótese. Depois altere somente o ponto necessário.

Validação mínima:

```bash
python -m pytest -q
```

Quando a mudança afetar geração, buffer ou fallback, rode também um fluxo manual com Ollama/eSpeak se o ambiente permitir.

## Segurança

Nunca:

- imprimir chave de API;
- aceitar chave pelo frontend;
- salvar chave no SQLite;
- colocar chave em `characters.json`;
- versionar `.env`;
- registrar prompts privados em logs por padrão;
- commitar `runtime/`.

## Git

Use commits com escopo coerente. Não use `git add -A` se houver mudanças fora da tarefa.

Para publicar assets iniciais que permanecem ignorados para futuras gerações:

```bash
git add -f app/static/assets/avatars app/static/assets/logo-cronotreta-final.png app/static/assets/fonts
```

O `.gitignore` deve continuar ignorando novos PNGs de avatar gerados localmente.

