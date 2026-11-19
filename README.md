# ContaBase — Canal de Instalação

Canal público de instalação do [ContaBase](https://github.com/contabase-app/contabase).

- Site e central de instalação: <https://contabase.pages.dev/>
- Central de métodos: <https://contabase.pages.dev/setup>
- Domínio legado: <https://get-contabase.pages.dev/> (mantido por compatibilidade)

## Uso

O canal Beta é o caminho público atual. A Stable ainda não foi publicada.

```bash
curl -fsSLo /tmp/contabase-install.sh https://contabase.pages.dev/beta/install.sh && bash /tmp/contabase-install.sh
```

Ou com versão específica:

```bash
curl -fsSLo /tmp/contabase-install.sh https://contabase.pages.dev/beta/install.sh && CONTABASE_VERSION=vX.Y.Z bash /tmp/contabase-install.sh
```

A versão exata servida por cada canal está definida no respectivo `install.sh` e no manifesto do canal.

## Central de instalação

A página `/setup` reúne os métodos:

- instalador guiado (recomendado);
- Docker Compose manual;
- binário da Release com systemd;
- Source legado com systemd.

A categoria de instalação de um clique está reservada para integrações futuras homologadas e não possui botões funcionais.

A central lê a versão, a data de publicação e os nomes exibidos de `/channels/beta.json` e `/channels/stable.json`. Assim, atualizar o canal atualiza os textos e os comandos com tag fixa sem editar a landing page. A central só libera comandos com tag fixa depois de validar o manifesto e não gera nem armazena segredos no navegador.

## Canais

| Canal | URL |
|-------|-----|
| Beta (atual) | `/beta/install.sh` |
| Stable (futuro) | `/install.sh` |

## Como funciona

1. O bootstrap do canal baixa o motor compartilhado de `/bootstrap/`.
2. O motor resolve o manifesto do canal e valida a tag pública.
3. A instalação é delegada ao helper da tag correspondente no repositório público.
4. O script real faz a triagem entre Docker, binário da Release ou Source legado.

## Versão pública atual

A versão pública atual é a release do canal Beta. A central descreve os métodos publicados e não anuncia métodos bloqueados.

## Prévia local

O site é estático. Para navegar localmente, sirva `public/` com o servidor embutido do Python:

```bash
python3 -m http.server 8787 --bind 127.0.0.1 --directory public
```

Abra <http://127.0.0.1:8787/>. A central de instalação fica em `/setup/` e a demonstração interativa em `/demo/painel.html`.

- Use `127.0.0.1` em vez de `0.0.0.0`: a prévia não deve ficar exposta na rede local.
- O servidor do Python ignora `public/_headers`. CSP, cache e `X-Robots-Tag` só valem em um servidor que leia esse arquivo, como o Cloudflare Pages.
- Não há `package.json` nem configuração de Live Server; basta Python 3.
- A prévia isolada de `/apoiar` usa outra porta e está descrita em [`docs/apoiar.md`](docs/apoiar.md).

## Domínio

`contabase.pages.dev` é o destino público. `get-contabase.pages.dev` permanece operacional para compatibilidade.

## Estrelas do GitHub

A landing e a central de instalação mostram a contagem de estrelas do repositório público sem chamar o GitHub a partir do navegador. O valor fica em [`public/github.json`](public/github.json), atualizado pelo workflow `.github/workflows/github-stars.yml` uma vez por dia.

Para atualizar manualmente:

```bash
python3 scripts/github/update_stars.py --check   # valida o snapshot atual
python3 scripts/github/update_stars.py           # consulta a API e grava se mudou
```

O workflow usa o `GITHUB_TOKEN` do próprio Actions e só faz commit quando a contagem de estrelas muda.

## Notas da versão em `/setup`

Hoje a central `/setup` é dedicada ao canal **Beta**. A seção **Novidades da versão** lê [`public/channels/beta-notes.json`](public/channels/beta-notes.json), um snapshot editorial curado e validado pelo workflow `.github/workflows/release-notes.yml`; o workflow não reescreve o arquivo automaticamente. O navegador não chama o GitHub.

Quando a Stable for publicada, o plano é copiar esta página para `/setup/beta` e deixar `/setup` com a Stable e o snapshot `stable-notes.json`.

```bash
python3 scripts/github/update_release_notes.py --channel beta --check
python3 scripts/github/update_release_notes.py --channel beta
```

O workflow roda diariamente, quando os manifestos mudam e manualmente pelo `workflow_dispatch`.

## Repositórios

- **Código fonte:** [contabase-app/contabase](https://github.com/contabase-app/contabase)
- **Canal de instalação:** [contabase-app/contabase-canal](https://github.com/contabase-app/contabase-canal)
