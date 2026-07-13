# Motor, buffer e runtime

Esta documentação define limites para agentes antes de mexer em geração, TTS, buffer ou persistência.

## Componentes

- FastAPI serve API, WebSocket e frontend estático.
- Ollama gera texto localmente.
- O validador extrai, repara e rejeita falas inválidas ou repetidas.
- eSpeak NG sintetiza WAV local.
- O motor prepara texto + áudio como uma unidade chamada raciocínio.
- O frontend reproduz o que já está pronto e acompanha eventos via WebSocket.
- SQLite guarda sessões e estado.

## Buffer

O buffer é real: ele depende de turnos prontos e segundos de áudio já sintetizados. Não crie progresso falso no frontend.

Quando houver starvation, a aplicação pode comunicar que o conselho está reorganizando o pensamento, mas não deve inventar fala nem áudio.

## Fallback anti-loop

Objetivo:

- evitar três ou mais respostas inválidas/repetidas travando a sessão;
- manter personagem e foco no tema;
- continuar sozinho quando o modelo local falha repetidamente;
- não sintetizar duplicatas óbvias.

Ao ajustar:

- preserve limites de repetição;
- registre motivo de fallback;
- prefira continuação local curta quando o modelo fica preso;
- não afrouxe validação a ponto de aceitar cópia literal;
- não endureça validação a ponto de impedir a primeira fala.

## TTS

Não chame shell para sintetizar. Preserve caminhos seguros e subprocesso sem interpolação perigosa.

WAVs são artefatos de `runtime/` e não devem ser commitados.

## WebSocket

Não renomeie eventos ou campos sem migrar todos os consumidores.

O frontend pode mudar o texto visível de status, mas não deve mudar payloads recebidos ou enviados.

## Testes relevantes

```bash
python -m pytest -q
python scripts/smoke_test.py
```

Para validação real com Ollama/eSpeak:

```bash
REAL_TEST_MODEL=qwen3:1.7b python scripts/real_integration_check.py
```

Use testes reais apenas quando o ambiente tiver modelo e voz disponíveis.

