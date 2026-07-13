<p align="center">
  <img src="app/static/assets/logo-cronotreta-final.png" alt="CRONOTRETA" width="420">
</p>

<h1 align="center">CRONOTRETA</h1>

<p align="center">
  <strong>Ideias antigas. Máquinas locais. Discussões infinitas.</strong>
</p>

<p align="center">
  <a href="https://www.python.org/"><img alt="Python 3.11+" src="https://img.shields.io/badge/Python-3.11%2B-3776AB?style=for-the-badge&logo=python&logoColor=white"></a>
  <a href="https://fastapi.tiangolo.com/"><img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-local-009688?style=for-the-badge&logo=fastapi&logoColor=white"></a>
  <a href="https://ollama.com/"><img alt="Ollama" src="https://img.shields.io/badge/Ollama-ready-111111?style=for-the-badge"></a>
  <img alt="Local-first" src="https://img.shields.io/badge/local--first-no%20cloud-8A2BE2?style=for-the-badge">
  <a href="LICENSE"><img alt="MIT License" src="https://img.shields.io/badge/license-MIT-F5C542?style=for-the-badge"></a>
</p>

<p align="center">
  <a href="#instalação-rápida-no-linuxwsl-debian-ou-ubuntu">Instalação</a> ·
  <a href="#execução">Execução</a> ·
  <a href="#como-jogar">Como jogar</a> ·
  <a href="#configuração">Configuração</a> ·
  <a href="#testes">Testes</a>
</p>

---

CRONOTRETA é um jogo narrativo local em que interpretações ficcionais de figuras
mitológicas, religiosas, filosóficas e científicas debatem um tema escolhido por você. O
Ollama gera as falas, o eSpeak NG cria as vozes e a aplicação prepara um buffer de texto e
áudio para manter a conversa contínua. A interface e todo o estado de execução ficam na sua
máquina.

> Personagens são interpretações ficcionais e procedurais, não representações históricas ou
> doutrinárias exatas.

## Visão rápida

| Característica | Detalhe |
| --- | --- |
| Runtime | FastAPI local com frontend estático sem build. |
| Geração | Ollama em `127.0.0.1:11434`, usando modelos já instalados. |
| Voz | eSpeak NG sintetiza WAVs localmente. |
| Privacidade | Sem telemetria, CDN, analytics ou API de nuvem obrigatória. |
| Persistência | SQLite e artefatos ficam em `runtime/`, ignorados pelo Git. |
| Assets | Logo, fontes pixeladas e avatares oficiais versionados no repositório. |

## Documentação do projeto

- [Setup do zero](docs/setup-from-zero.md): instalação limpa em Linux/WSL e Windows.
- [Guia para agentes](docs/agent-guide.md): regras de escopo, segurança, validação e Git.
- [Guia visual DOS/dark fantasy](docs/ui-style-guide.md): padrões de UI, fontes, paleta e copy.
- [Avatares e assets](docs/avatar-assets.md): geração, versionamento e pós-processamento.
- [Motor e runtime](docs/runtime-engine.md): limites para buffer, fallback, TTS e WebSocket.

## Pré-requisitos

- Python 3.11 ou mais recente, com `venv` e `pip`;
- [Ollama](https://ollama.com/) instalado e em execução local em `127.0.0.1:11434`;
- pelo menos um modelo de texto já instalado no Ollama, recomendado: `qwen3.5:4b` ou `qwen3:1.7b`;
- eSpeak NG com uma voz `pt-br` ou `pt` disponível;
- SQLite 3, usado pelo banco local da aplicação;
- navegador atual com suporte a JavaScript ES Modules e reprodução de WAV.

Não há processo de build do frontend. Depois da instalação das dependências Python e dos
programas locais, o jogo funciona sem internet.

## Instalação rápida no Linux/WSL Debian ou Ubuntu

Na raiz do repositório, cole o bloco abaixo. Ele instala pacotes do sistema, instala o
Ollama se ainda não existir, inicia o serviço local, baixa o modelo recomendado, prepara o
ambiente Python e abre a aplicação.

```bash
sudo apt-get update && \
sudo apt-get install -y python3 python3-venv python3-pip curl ca-certificates espeak-ng sqlite3 && \
command -v ollama >/dev/null 2>&1 || curl -fsSL https://ollama.com/install.sh | sh && \
(pgrep -x ollama >/dev/null || (ollama serve >/tmp/cronotreta-ollama.log 2>&1 &)) && \
until curl -fsS http://127.0.0.1:11434/api/tags >/dev/null 2>&1; do sleep 1; done && \
ollama pull qwen3.5:4b && \
chmod +x scripts/setup.sh scripts/run.sh && \
scripts/setup.sh && \
scripts/run.sh
```

Se a máquina tiver pouca memória, troque a linha do modelo por:

```bash
ollama pull qwen3:1.7b
```

O comando acima usa `sudo` apenas para instalar pacotes do sistema. A aplicação, o banco
SQLite, os WAVs e os logs ficam no diretório local do projeto.

## Instalação manual no Linux

O script verifica a versão do Python, cria `.venv`, instala `requirements.txt`, cria os
diretórios locais e informa o estado de Ollama e eSpeak. Ele não instala programas do sistema
nem baixa modelos.

```bash
chmod +x scripts/setup.sh scripts/run.sh
scripts/setup.sh
scripts/run.sh
```

Para fazer a instalação manualmente:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m app
```

Em distribuições Debian/Ubuntu, o pacote do sintetizador normalmente se chama `espeak-ng`.
Consulte o gerenciador de pacotes da sua distribuição; o projeto nunca tenta instalá-lo com
privilégios elevados.

## Instalação no Windows

No PowerShell, a partir da raiz do projeto:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
scripts\setup.ps1
scripts\run.ps1
```

Instalação manual:

```powershell
py -3.11 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m app
```

Se o eSpeak NG estiver fora dos caminhos usuais, informe o executável antes de iniciar:

```powershell
$env:ESPEAK_PATH = "C:\Program Files\eSpeak NG\espeak-ng.exe"
scripts\run.ps1
```

## Modelo local

A aplicação seleciona, nessa ordem, `qwen3.5:4b`, `qwen3:4b-instruct`, `qwen3:4b`,
`gemma3:4b`, `qwen3:1.7b`, `qwen3:0.6b` ou o primeiro modelo compatível retornado pelo
Ollama. A lista da configuração mostra somente modelos já instalados.

Entre os modelos compactos verificados no desenvolvimento, `qwen3:1.7b` é a opção
recomendada para equilibrar consumo, personalidade e coerência. `qwen3:0.6b` permanece como
opção ultraleve, mas pode perder nuances, repetir construções e exigir mais reparos,
especialmente com muitos participantes. O resultado também depende do hardware, da
quantização, do tema e da versão instalada do modelo.

Para instalar manualmente o modelo sugerido de maior qualidade:

```bash
ollama pull qwen3.5:4b
```

Uma alternativa mais leve, para máquinas com menos memória, é:

```bash
ollama pull qwen3.5:2b
```

Esses comandos são apenas exemplos. Nenhum `ollama pull` é executado automaticamente.

### Qualidade do conselho e das vozes

- Cada personagem padrão possui contrato de personalidade, ritmo, movimentos retóricos e
  vocabulário característico enviados ao modelo em cada turno.
- Uma política relacional pondera concordância, discordância, nuance e provocação conforme
  os interlocutores. Relações de forte oposição, como Javé e Satanás, tornam a concordância
  rara sem obrigar contradição artificial em toda fala.
- A primeira fala responde diretamente ao tema, sem pressupor que exista um interlocutor
  anterior com quem concordar.
- Respostas repetidas ou muito próximas do histórico são descartadas antes do TTS. O motor
  tenta reparar ou gerar outra fala, em vez de sintetizar a cópia.
- Os 40 perfis padrão usam pitches exclusivos e bem espaçados. Velocidade, amplitude e pausa
  também participam da identidade vocal; a variação audível final depende do eSpeak NG e da
  voz base disponível.

## Execução

Com o ambiente virtual ativo:

```bash
python -m app
```

Por padrão, o servidor fica restrito à interface local em:

```text
http://127.0.0.1:8765
```

Os scripts `run.sh` e `run.ps1` aguardam o health check real e então abrem essa página. O
servidor permanece no processo principal e encerra com `Ctrl+C`.

## Como jogar

1. Escreva um tema com 10 a 2.000 caracteres.
2. Escolha entre 2 e 8 participantes; a configuração avançada permite até 12.
3. Selecione modelo, contexto, limite de falas, temperatura, buffer e áudio.
4. Inicie a preparação. O debate só é liberado quando houver turnos e segundos de áudio
   suficientes no buffer real.
5. Durante a conversa, pause, retome, silencie, altere o volume ou envie uma intervenção.
6. Encerre quando desejar e exporte o registro completo em Markdown.

Ao receber uma intervenção, o conselho termina o áudio atual, preserva o que já foi tocado e
refaz somente o trecho futuro do buffer. Sessões que estavam ativas quando o servidor parou
são marcadas como interrompidas e podem ser continuadas pelo arquivo de sessões.

## Configuração

As opções podem ser definidas por variáveis de ambiente:

| Variável | Padrão | Finalidade |
| --- | --- | --- |
| `COUNCIL_HOST` | `127.0.0.1` | Endereço em que o servidor escuta. |
| `COUNCIL_PORT` | `8765` | Porta HTTP local. |
| `COUNCIL_LOW_RESOURCE_MODE` | `auto` | Usa um worker TTS e reduz polling em máquinas com até 4 CPUs ou 9 GiB de RAM; aceite também `true` ou `false`. |
| `OLLAMA_BASE_URL` | `http://127.0.0.1:11434` | Endpoint do Ollama. |
| `OLLAMA_MODEL` | seleção automática | Modelo preferido já instalado. |
| `OLLAMA_TIMEOUT` | `180` | Limite de uma geração, em segundos. |
| `ESPEAK_PATH` | detecção automática | Caminho completo do executável eSpeak NG. |
| `RUNTIME_DIR` | `runtime` | Banco, áudios, sessões exportadas e logs. |
| `LOG_LEVEL` | `INFO` | Nível dos logs (`DEBUG`, `INFO`, `WARNING` ou `ERROR`). |
| `DETAILED_LOGS` | `false` | Habilita diagnóstico adicional; desligado por privacidade. |

### Avatares por IA com OpenAI

CRONOTRETA pode gerar retratos PNG em pixel art para personagens usando a API de imagens da
OpenAI. Esse recurso é opcional, executa somente no backend ou no script local e possui
cobrança separada da assinatura do ChatGPT. Cada regeneração pode gerar novo custo.

Crie um arquivo `.env` na raiz do projeto, ou defina as variáveis no ambiente:

```env
OPENAI_API_KEY=sua_chave
OPENAI_IMAGE_MODEL=gpt-image-1.5
AVATAR_IMAGE_QUALITY=low
AVATAR_IMAGE_SIZE=1024x1024
AVATAR_MAX_BATCH=5
AVATAR_OUTPUT_FORMAT=png
AVATAR_BACKGROUND=transparent
AVATAR_PIXEL_BASE_SIZE=64
```

O repositório inclui apenas `.env.example`. O `.gitignore` impede commit de `.env`,
`runtime/` e novos PNGs gerados em `app/static/assets/avatars/`.

O conjunto inicial de avatares, fontes locais e logo oficial é versionado como asset do
produto. Regenerações locais continuam ignoradas por padrão; se for necessário substituir o
lote oficial, use `git add -f` conscientemente nos arquivos de avatar.

Uso recomendado:

```bash
python scripts/generate_avatars.py --missing --dry-run
python scripts/generate_avatars.py --missing --max-images 5
python scripts/generate_avatars.py --character jesus-cristo
python scripts/generate_avatars.py --character socrates --force
python scripts/generate_avatars.py --missing --zip
```

No PowerShell:

```powershell
[Environment]::SetEnvironmentVariable("OPENAI_API_KEY", "SUA_CHAVE_AQUI", "User")
```

Feche e abra novamente o terminal após definir a variável de usuário.

Detalhes de segurança e custo:

- a chave nunca é enviada ao navegador;
- o endpoint `/api/avatars/generate` recebe apenas `character_id` e `force`, nunca prompt
  arbitrário;
- o prompt é montado no backend a partir de `name`, `short_description`,
  `visual_description`, `visual_tags` e `avatar_negative_notes`;
- `--dry-run` não chama a API e não gera custo;
- arquivos existentes são ignorados, exceto com `--force`;
- o pós-processamento cria localmente as versões 64, 128 e 256 com nearest-neighbor;
- `gpt-image-2` pode estar disponível na conta, mas não deve ser assumido como compatível
  com `background=transparent`; use um modelo que aceite PNG com alpha real;
- configure orçamento, alertas e limites no projeto da API antes de rodar lotes.

O painel técnico recolhível mostra modelo, contexto, estado, saúde do buffer, latências,
próximo agente, estimativa de contexto e conexão WebSocket. Alterações feitas na tela de
configurações são persistidas somente no diretório de execução local.

## Dados e privacidade

- Os prompts são enviados apenas ao endereço local configurado em `OLLAMA_BASE_URL`.
- Vozes são sintetizadas por um subprocesso local do eSpeak NG, sem `shell`.
- Não há telemetria, analytics, CDN, fonte remota ou API de nuvem.
- O banco SQLite, WAVs, logs, personagens personalizados e Markdown ficam em `runtime/`.
- O log detalhado vem desativado e prompts privados não são registrados por padrão.
- Excluir uma sessão remove os artefatos que pertencem a ela; arquivos não são publicados.

Para um ambiente realmente isolado, instale previamente as dependências e modelos e mantenha
`COUNCIL_HOST=127.0.0.1` e `OLLAMA_BASE_URL` apontando para a própria máquina.

## Testes

A suíte usa clientes falsos para Ollama e eSpeak e, portanto, não baixa modelo nem depende de
áudio real:

```bash
source .venv/bin/activate        # Linux
pytest
python scripts/smoke_test.py
```

No Windows:

```powershell
.venv\Scripts\Activate.ps1
pytest
python scripts\smoke_test.py
```

O smoke test sobe o servidor em uma porta livre, verifica `/api/health`, lista o catálogo e
cria uma sessão sem iniciar inferência. O processo temporário e os arquivos de execução são
encerrados mesmo quando uma asserção falha.

Com Ollama e eSpeak NG disponíveis, a integração real pode ser verificada sem gravar uma
sessão permanente:

```bash
REAL_TEST_MODEL=qwen3:1.7b python scripts/real_integration_check.py
```

Por padrão, o script valida um turno completo até o WAV. Defina
`REAL_TEST_FULL_BUFFER=1` para aguardar também toda a margem inicial; em CPU, isso pode levar
vários minutos. Para medir o perfil ultraleve conscientemente, substitua o modelo por
`qwen3:0.6b`.

## Solução de problemas

### Ollama não conectado

Confirme que `ollama serve` está em execução e teste `http://127.0.0.1:11434/api/tags`.
Revise `OLLAMA_BASE_URL` se usa outra porta. O health check diferencia servidor indisponível
de modelo ausente.

### Modelo não encontrado

Execute `ollama list` e selecione exatamente um nome instalado. Instale um modelo com
`ollama pull ...` somente quando desejar; a aplicação não faz downloads automáticos.

### eSpeak NG não encontrado

Execute `espeak-ng --voices` no Linux ou informe `ESPEAK_PATH` no Windows. Reinicie o servidor
após alterar o caminho.

### A voz `pt-br` não aparece

Atualize uma instalação completa do eSpeak NG. A detecção tenta variantes de `pt-br` e depois
`pt`; se nenhuma funcionar, o health check apresenta o erro real em vez de simular áudio.

### O navegador bloqueou o áudio

Clique em iniciar ou em continuar dentro da página. Navegadores exigem uma interação explícita
antes da primeira reprodução. Confira também mudo, volume da sessão e volume do sistema.

### Geração lenta ou buffer esvaziando

Escolha um modelo menor, use o modo de buffer Seguro ou reduza o número de participantes. O
modo de recuperação encurta temporariamente novas falas e retoma a reprodução quando houver
dois áudios prontos. O frontend nunca inventa uma fala para ocultar falta de buffer.

O perfil de baixo consumo é ativado automaticamente em hardware limitado. Ele reduz consultas
de acompanhamento, agrupa atualizações visuais e usa somente um processo TTS por vez. Para
forçá-lo em Linux, inicie com `COUNCIL_LOW_RESOURCE_MODE=true scripts/run.sh`; no PowerShell,
use `$env:COUNCIL_LOW_RESOURCE_MODE = "true"` antes de `scripts\run.ps1`.

Na preparação, o número mínimo pode ser reduzido com segurança até três falas quando os WAVs
reais já cobrem uma margem ampla acima do alvo. Falas curtas continuam obedecendo ao mínimo do
modo escolhido. Isso evita ficar preso em uma contagem fixa quando poucos áudios longos já
oferecem mais tempo protegido do que o necessário.

### Porta ocupada

Escolha outra porta antes de iniciar:

```bash
COUNCIL_PORT=8877 scripts/run.sh
```

No PowerShell: `$env:COUNCIL_PORT = "8877"`.

### Sessão interrompida

Abra **Sessões anteriores** e use **Continuar sessão**. O transcript e o resumo são preservados;
áudios incompletos são descartados e o buffer é preparado novamente.

### Arquivos WAV antigos ocupando espaço

Exclua as sessões correspondentes pela interface. Com o servidor parado, também é seguro
remover diretórios de sessões órfãs em `runtime/audio/`; não apague áudio enquanto uma sessão
estiver ativa.

### O servidor não abre o navegador

Acesse manualmente `http://127.0.0.1:8765`. Em servidores sem ambiente gráfico, essa é a forma
esperada de uso. Consulte `runtime/logs/app.log` se o health check não responder.

## Estrutura

```text
app/                  backend FastAPI, domínio, serviços e frontend estático
docs/                 guias para setup, UI, assets, agentes e runtime
runtime/              banco e artefatos locais ignorados pelo Git
scripts/              instalação, execução e smoke test multiplataforma
tests/                testes unitários e integração com fakes
requirements.txt      dependências reproduzíveis da aplicação
pyproject.toml        metadados e configuração das ferramentas
```

## Licença

Distribuído sob a licença MIT. Consulte [`LICENSE`](LICENSE).
