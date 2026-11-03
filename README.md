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

## Versão pública atual e próxima versão

A versão pública atual é a release do canal Beta. A preparação da próxima versão (menu simplificado, Source Bootstrap indisponível, atualização guiada, permissões mais restritivas, proteção contra xtrace, política D1-A e Docker por digest no instalador guiado) está descrita na central, mas não deve ser anunciada como disponível antes da publicação.

## Domínio

`contabase.pages.dev` é o destino público. `get-contabase.pages.dev` permanece operacional para compatibilidade. O plano de migração, o inventário de referências e a ordem de ativação estão em [`docs/dominio-migracao.md`](docs/dominio-migracao.md).

## Repositórios

- **Código fonte:** [contabase-app/contabase](https://github.com/contabase-app/contabase)
- **Canal de instalação:** [contabase-app/contabase-canal](https://github.com/contabase-app/contabase-canal)
