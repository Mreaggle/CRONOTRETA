# Guia visual DOS/dark fantasy

A interface deve parecer um jogo DOS/VGA de investigação filosófica e fantasia sombria. O objetivo não é “dashboard moderno”, mas sim painel ritualístico, legível e local.

## Direção visual

- Fundo predominantemente negro/azul muito escuro.
- Painéis retangulares, sem cantos modernos.
- Bordas rígidas, duplas ou em relevo.
- Sombras sem blur.
- Botões físicos, pressionáveis, estilo DOS.
- Avatares quadrados e pixelados.
- Balões de diálogo com aparência de NPC retrô.
- Tipografia pixelada local.

## Paleta

Use variáveis CSS em `app/static/styles.css`. Evite cores literais novas fora dos tokens já definidos.

Cores base:

- `--void-950`
- `--night-925`
- `--night-900`
- `--lunar-blue`
- `--lunar-lavender`
- `--moonlight-pink`
- `--star-gold`
- `--ritual-amber`
- `--salmon-moon`

Não usar verde de dashboard como cor principal.

## Fontes

Use apenas assets locais em `app/static/assets/fonts/pixel_operator/`.

- Títulos e botões: `--font-display`.
- Texto geral: `--font-dialog`.
- Dados técnicos quando necessário: `--font-mono`.

Não usar Google Fonts, CDN, Bootstrap, Tailwind ou bibliotecas de UI.

## Textos visíveis

O frontend pode traduzir termos técnicos para camada narrativa, mas o valor interno não deve mudar.

Exemplo:

```js
preparing -> "O limiar se abre"
running -> "Conselho em curso"
paused -> "O rito foi suspenso"
```

Preserve:

- estado interno;
- payload;
- enum;
- endpoint;
- evento WebSocket.

## Preparação e loading

A barra de progresso deve refletir progresso real. Frases decorativas podem rotacionar, mas não podem avançar estado, alterar timers funcionais ou disparar geração.

Não exibir na tela principal termos como:

- TTS;
- WAV;
- WebSocket;
- worker;
- tokens;
- inferência;
- cache;
- API.

Esses termos podem aparecer em logs ou painel técnico recolhível quando necessário.

## Acessibilidade

- Foco visível sempre.
- Seleção não pode depender apenas de cor.
- Botões com área tocável adequada.
- `aria-live` apenas para mudanças reais de estado; frases cosméticas não devem ficar sendo anunciadas.
- Respeitar `prefers-reduced-motion`.

