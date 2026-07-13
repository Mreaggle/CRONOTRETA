# Instruções para agentes no CRONOTRETA

Antes de alterar o projeto, leia:

- [docs/agent-guide.md](docs/agent-guide.md)
- [docs/setup-from-zero.md](docs/setup-from-zero.md)
- [docs/ui-style-guide.md](docs/ui-style-guide.md)
- [docs/avatar-assets.md](docs/avatar-assets.md)
- [docs/runtime-engine.md](docs/runtime-engine.md)

Regras de trabalho:

- Preserve contratos de API, schemas, payloads, estados internos e lógica do motor, salvo quando a tarefa pedir explicitamente.
- Não versionar `.env`, chaves, banco SQLite, logs, WAVs, sessões locais ou jobs de avatar.
- Não expor `OPENAI_API_KEY` no frontend, logs, Markdown exportado, banco ou commits.
- Para mudanças visuais, trate `app/static/app.js`, `components.js`, `index.html` e `styles.css` como camada de apresentação. Não altere eventos, IDs funcionais ou payloads.
- Para mudanças no motor, rode a suíte completa e registre qualquer falha real.
- Para assets gerados inicialmente, use `git add -f` apenas nos arquivos intencionais. O `.gitignore` deve continuar ignorando novas gerações locais.
- Validação mínima antes de entregar: `python -m pytest -q`.

