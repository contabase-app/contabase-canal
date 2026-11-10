# Publicação de release no canal

Este runbook descreve a publicação de uma versão já publicada no repositório
`contabase-app/contabase`. O canal nunca aponta para branch; toda entrada aponta
para uma tag e um commit públicos.

## Artefatos do canal autenticado

Uma versão publicada usa três artefatos além da GitHub Release:

- `public/channels/<canal>.json` — manifesto do canal com `version`, `commit` e
  `updater_manifest_sha256`;
- `public/channels/releases-v1.json` — catálogo de releases com `version`,
  `channel`, `commit`, `published_at`, `state`, `methods` e
  `updater_manifest_sha256`;
- `public/updaters/<versao>/updater.sha256` — manifesto autenticado do bundle
  de updater da versão.

Não edite esses arquivos manualmente. Eles são gerados pelo script do canal a
partir de uma tag pública.

## Gerar os candidatos

Use um checkout público e limpo da tag exata. Não use worktree de
desenvolvimento, branch móvel ou commit não publicado.

```bash
python3 scripts/channels/generate_release.py \
  --source-root /caminho/checkout-publico-da-tag \
  --version vX.Y.Z-beta.N \
  --commit <SHA40> \
  --published-at <RFC3339-UTC> \
  --evidence /caminho/evidence.json \
  --catalog-base public/channels/releases-v1.json \
  --manifest-base public/channels/beta.json \
  --output /tmp/contabase-canal-candidate
```

- Se `public/channels/releases-v1.json` ainda não existir, omita
  `--catalog-base` e trate o arquivo gerado como catálogo inicial.
- O script grava `updater.sha256`, `releases-v1.json` e `beta.json` no diretório
  de saída.
- O campo `updater_manifest_sha256` do manifesto do canal deve ser igual ao
  SHA-256 do `updater.sha256` gerado.
- O `commit` do manifesto, do catálogo e do cabeçalho do `updater.sha256` deve
  ser o mesmo commit público da tag.

## Publicar

Copie os candidatos para o diretório público correspondente:

```bash
mkdir -p public/updaters/vX.Y.Z-beta.N
install -m 0644 /tmp/contabase-canal-candidate/updater.sha256 \
  public/updaters/vX.Y.Z-beta.N/updater.sha256
install -m 0644 /tmp/contabase-canal-candidate/releases-v1.json \
  public/channels/releases-v1.json
install -m 0644 /tmp/contabase-canal-candidate/beta.json \
  public/channels/beta.json
```

Para o canal Stable, use `stable.json` e mantenha `version: null` enquanto não
houver uma Stable publicada e homologada.

## Validar

Antes do commit, confira:

- `version` do manifesto é exatamente a tag publicada;
- `commit` tem 40 hexadecimais e corresponde à tag;
- `updater_manifest_sha256` tem 64 hexadecimais e corresponde ao arquivo
  publicado;
- o catálogo contém `state` e `methods` compatíveis com a evidência de
  homologação;
- nenhum canal aponta para branch, `latest`, `main`, `beta`, `dev` ou `stable`.

Depois do deploy, valide os endpoints:

```bash
curl -fsS https://get-contabase.pages.dev/channels/beta.json
curl -fsS https://get-contabase.pages.dev/channels/releases-v1.json
curl -fsS https://get-contabase.pages.dev/channels/stable.json
curl -fsS https://get-contabase.pages.dev/updaters/vX.Y.Z-beta.N/updater.sha256
```

## Limites

- Não publique o canal antes da tag, da GitHub Release, dos artifacts, do GHCR
  e do smoke de instalação/atualização estarem aprovados.
- Não sobrescreva uma versão fixa já publicada.
- Não gere manifests a partir de commit não publicado.
- Não inclua arquivos de site, landing, setup ou outros trabalhos independentes
  no commit de publicação do canal.
