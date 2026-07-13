# Avatares e assets visuais

O projeto inclui um conjunto inicial de avatares em pixel art para os personagens padrão. Esses PNGs são assets iniciais do produto.

## Diretórios

```text
app/static/assets/logo-cronotreta-final.png
app/static/assets/fonts/
app/static/assets/avatars/source/
app/static/assets/avatars/256/
app/static/assets/avatars/128/
app/static/assets/avatars/64/
```

A UI usa preferencialmente a versão `128`.

## Regra de versionamento

Os assets iniciais podem ser versionados com `git add -f`, mesmo que os PNGs de avatar sejam ignorados.

Depois disso, o `.gitignore` deve continuar ignorando novas gerações:

```text
app/static/assets/avatars/source/*.png
app/static/assets/avatars/256/*.png
app/static/assets/avatars/128/*.png
app/static/assets/avatars/64/*.png
```

Isso evita commitar lotes pagos ou testes locais sem intenção.

## Geração por API

O gerador local usa:

```bash
python scripts/generate_avatars.py --missing --dry-run
python scripts/generate_avatars.py --missing --max-images 5
python scripts/generate_avatars.py --character jesus-cristo
python scripts/generate_avatars.py --character socrates --force
```

Variáveis:

```env
OPENAI_API_KEY=
OPENAI_IMAGE_MODEL=gpt-image-1.5
AVATAR_IMAGE_QUALITY=low
AVATAR_IMAGE_SIZE=1024x1024
AVATAR_MAX_BATCH=5
AVATAR_OUTPUT_FORMAT=png
AVATAR_BACKGROUND=transparent
AVATAR_PIXEL_BASE_SIZE=64
```

`gpt-image-2` pode estar disponível para geração, mas não deve ser assumido como compatível com `background=transparent`. Para assets transparentes, use um modelo que aceite PNG com alpha e valide o resultado.

## Prompt visual

O prompt base fica em:

```text
app/data/avatar_prompt.txt
```

Prioridades:

1. Identificação imediata do personagem.
2. Face, cabelo, barba, roupa, adorno ou objeto simples.
3. Poucas cores.
4. Blocos sólidos.
5. Silhueta legível em 64×64.
6. Transparência real.

Evite:

- excesso de adereços;
- textura ruidosa;
- hatching;
- crosshatching;
- riscos pretos aleatórios;
- brilho moderno;
- fundo;
- moldura;
- texto na imagem.

## Pós-processamento

O arquivo `source` é a imagem original. As versões `64`, `128` e `256` são geradas localmente com nearest-neighbor. Não use interpolação suave.

Validações esperadas:

- assinatura PNG;
- modo RGBA;
- canal alpha real;
- dimensões válidas;
- hash SHA-256 em metadados;
- nada de chave ou prompt privado em logs.

