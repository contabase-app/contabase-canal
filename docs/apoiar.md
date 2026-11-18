# Página de apoio ao ContaBase (`/apoiar`)

Status: **ativa no artefato local, com publicação pendente**. A página `/apoiar` está gerada com GitHub Sponsors (`https://github.com/sponsors/contabase-app`) e Pix estático (`a61c7a2e-8496-4e6c-91b2-ff80571ea252`, recebedor `Alpes Data | Vitor Faustino`, valor livre). Além do QR Code e da chave, a página oferece o **PIX Copia e Cola** (BR Code completo, idêntico byte a byte ao payload do QR e validado por CRC16). A fonte continua em `site/apoiar/`; o artefato em `public/apoiar/` é gerado pelo script e não deve ser editado à mão.

> A publicação no Cloudflare Pages ainda não foi confirmada. O domínio público pode responder com a home em `/apoiar/` por fallback; HTTP 200 não é prova de publicação. A verificação futura deve conferir o título real da página, o conteúdo do PIX e o `content-type` do PNG.

O menu superior segue a ordem da home: Recursos, Telas, Transparência, Ajuda, Apoiar, GitHub e Instalar. Na central de instalação, o botão Instalar é omitido no desktop e permanece no menu móvel apontando para `#metodos`.

O estado desativado continua sendo o padrão do gerador em um checkout sem `public/apoiar/`. Para desligar a página, use `disable` e remova os links editoriais de rodapé.

O campo de nome do recebedor no BR Code aceita até 25 caracteres. Por isso o QR Code usa `Alpes Data | V. Faustino`, enquanto a página exibe o nome completo `Alpes Data | Vitor Faustino`. A chave, a descrição e a cidade permanecem as do QR original. O código oferecido no botão **Copiar PIX Copia e Cola** é o payload EMV completo decodificado do próprio QR (`pix.br_code` no config), exibido integralmente em um campo selecionável desde o carregamento; copiar apenas a chave PIX não é equivalente ao Copia e Cola.

PIX Copia e Cola e Chave PIX usam o mesmo componente de campo: rótulo em caixa alta, borda discreta, fundo de código e tipografia monoespaçada. O BR Code não fica oculto em um componente expansível; ele quebra visualmente dentro do campo e o valor copiado continua sendo a string canônica sem quebras ou espaços inseridos.

As duas ações são independentes e usam a Clipboard API em contexto seguro, com fallback por `execCommand` apenas quando necessário:

| Ação | Conteúdo copiado | Mensagem de sucesso |
|---|---|---|
| Copiar PIX Copia e Cola | BR Code completo, byte a byte | `PIX Copia e Cola copiado!` |
| Copiar chave PIX | Somente a chave | `Chave PIX copiada!` |

Se as duas formas de cópia falharem, a página mostra `Não foi possível copiar. Selecione e copie manualmente.`, abre o bloco do código e seleciona o texto para cópia manual. Não há mensagem de sucesso falsa. O feedback fica em uma região `role="status"` com `aria-live="polite"`.

## Reconhecimento do site

O site público deste repositório não usa Astro, Hugo, Next ou outro gerador. Ele é HTML, CSS e JavaScript estáticos em `public/`, servidos pelo Cloudflare Pages em `contabase.pages.dev`.

| Item | Situação atual |
|---|---|
| Ponto de publicação | `public/` (diretório estático do Cloudflare Pages) |
| Build | Não há etapa de build no repositório. Não existe `package.json` na raiz, `astro.config`, `hugo.toml`, `wrangler.toml` ou workflow de publicação. |
| Navegação | Cabeçalho e rodapé escritos diretamente em `public/index.html`, `public/setup/index.html` e `public/404.html`. |
| Sitemap | `public/sitemap.xml`, mantido manualmente. |
| Cabeçalhos e CSP | `public/_headers`, com regras por rota. |
| Domínio ativo | `https://contabase.pages.dev`; `get-contabase.pages.dev` é compatibilidade legada. |

Como não há build, a proteção do recurso desativado é estrutural: a fonte fica fora de `public/`. Um arquivo ausente do diretório publicado não é emitido, independentemente de `noindex`, menu ou sitemap.

## Arquivos

| Arquivo | Função |
|---|---|
| `site/apoiar/index.html` | Template da página. Não é servido pelo Cloudflare Pages. |
| `site/apoiar/apoiar.css` | Estilo da página, fora do artefato público. |
| `site/apoiar/apoiar.js` | Cópia do BR Code/chave, feedback acessível e seleção manual em caso de falha. |
| `site/apoiar/config.example.json` | Esquema de configuração, vazio de propósito. |
| `site/apoiar/config.json` | Destinos oficiais confirmados, incluindo `pix.br_code`. |
| `site/apoiar/pix-qr.png` | QR Code Pix estático revisado, reemitido com o recebedor atualizado. |
| `scripts/support/apoiar.py` | Valida a configuração, ativa/desativa o recurso, gera a prévia e audita o artefato. |
| `scripts/support/pix_brcode.py` | Valida o BR Code/CRC16 e decodifica o payload do PNG sem dependências externas. |
| `tests/apoiar/test_apoiar_gate.py` | Testes do portão, dos validadores, do payload e do ciclo ativa/desativa. |
| `tests/apoiar/test_apoiar_browser.mjs` | Teste real de clipboard, feedback, teclado, contraste e responsividade. |
| `public/apoiar/index.html`, `public/apoiar/pix-qr.png`, `public/assets/apoiar.css`, `public/assets/apoiar.js` | Artefatos gerados. Não editar à mão. |

## Recurso desativado (estado padrão do gerador)

Em um checkout sem `public/apoiar/`, o estado desativado é comprovado por:

```bash
python3 scripts/support/apoiar.py status
python3 scripts/support/apoiar.py check
```

`check` falha se encontrar qualquer um destes sinais no artefato público:

- `public/apoiar/` ou `public/apoiar/index.html`;
- `public/apoiar/pix-qr.png`;
- `public/assets/apoiar.css`;
- `public/assets/apoiar.js`;
- `/apoiar`, `Apoiar o projeto`, `GitHub Sponsors` ou `Chave Pix` em HTML, XML, JS, CSS, JSON, texto ou `_headers`;
- bloco do `/apoiar` no `sitemap.xml` ou em `_headers`.

O `robots.txt` não aponta para a página, o sitemap não a lista e nenhum menu ou rodapé do site público a referencia. `noindex` não é usado como substituto do controle de emissão.

## Prévia local

A prévia é gerada fora de `public/`, com os destinos mascarados, `noindex` e um aviso de que a página não está publicada:

```bash
python3 scripts/support/apoiar.py preview --output /tmp/apoiar-preview --force
python3 -m http.server 8788 --bind 127.0.0.1 --directory /tmp/apoiar-preview
```

A prévia nunca contém perfil de GitHub Sponsors, chave Pix, QR Code ou botão de pagamento. Ela serve para revisar layout, textos, responsividade e acessibilidade antes da ativação.

## Ativação

A ativação só deve acontecer depois que todos os destinos oficiais estiverem confirmados. Não invente chave Pix, titular, perfil de patrocínio, URL de carteira ou lista de apoiadores.

### 1. Confirmar os destinos

- GitHub Sponsors: confirmar o perfil oficial e copiar a URL exata `https://github.com/sponsors/<perfil>`.
- Pix: confirmar a chave oficial com o responsável pelo projeto. A chave será pública na página.
- BR Code (Pix Copia e Cola): extrair o payload completo codificado no QR (leitura local confiável ou código fornecido pelo banco) e preencher `pix.br_code`. O gerador recusa BR Code com estrutura TLV inválida, CRC16 incorreto, campo de valor fixo, payload dinâmico, descrição divergente ou chave interna diferente da `pix.key` configurada.
- QR Code: gerar o QR Code Pix pelo aplicativo do banco ou por ferramenta local confiável, conferir o recebedor e testar a leitura. O gerador aceita somente PNG de 128 a 2000 px, aproximadamente quadrado e com até 512 KiB; além da geometria, ele decodifica o PNG e exige que o texto seja exatamente igual a `pix.br_code`. Não use serviço externo que receba a chave.
- Apoiadores públicos: obter autorização explícita de cada pessoa ou organização antes de incluir nome, marca ou link.

### 2. Criar a configuração

```bash
cp site/apoiar/config.example.json site/apoiar/config.json
```

Preencha `site/apoiar/config.json`:

```json
{
  "schema_version": 1,
  "github_sponsors": "https://github.com/sponsors/<perfil-confirmado>",
  "pix": {
    "key": "<chave-confirmada>",
    "holder": "<nome-publico-opcional>",
    "description": "<descricao-publica-opcional>",
    "br_code": "<brcode-completo-do-qr-copia-e-cola>",
    "qr_image": "pix-qr.png"
  },
  "supporters": [
    {
      "name": "<nome-autorizado>",
      "url": "https://<url-autorizada>",
      "since": "2026",
      "consent": true
    }
  ]
}
```

Regras aplicadas pelo gerador:

- `github_sponsors` precisa ser HTTPS, host `github.com`, caminho `/sponsors/<perfil>` e sem parâmetros ou credenciais;
- `pix.key` não pode ser vazia, ter caracteres de controle, exceder 77 caracteres ou parecer exemplo;
- `pix.br_code` é obrigatório, precisa ter estrutura TLV EMV íntegra, formato estático (`01=11`), moeda BRL (`53=986`), país `BR`, TXID `***`, ausência do campo 54 (valor fixo), CRC16-CCITT válido, GUI `br.gov.bcb.pix`, a mesma chave de `pix.key` e a descrição equivalente à `pix.description`;
- `pix.description` é opcional, texto público de até 120 caracteres; a comparação com o BR Code ignora acentos, porque o payload preserva a representação ASCII;
- `pix.qr_image` é relativo ao config ou absoluto, precisa ser PNG revisado e decodificar exatamente o mesmo payload de `pix.br_code`;
- cada apoiador exige `consent: true`; a lista é opcional;
- valores de exemplo, placeholders e `config.example.json` são recusados.

O arquivo `config.json` contém apenas dados que serão públicos na página. Ainda assim, revise antes de versionar. Não coloque tokens, cookies, dados bancários, comprovantes ou informações fiscais.

### 3. Gerar e validar

```bash
python3 scripts/support/apoiar.py enable --config site/apoiar/config.json
python3 scripts/support/apoiar.py check
```

O comando `enable`:

1. valida a configuração, o BR Code e o PNG do QR Code;
2. decodifica o PNG e compara o texto com `pix.br_code` byte a byte;
3. renderiza `public/apoiar/index.html`;
4. copia o QR para `public/apoiar/pix-qr.png`;
5. gera `public/assets/apoiar.css` e `public/assets/apoiar.js`;
6. adiciona a entrada marcada ao `public/sitemap.xml`;
7. adiciona o bloco de CSP e cache do `/apoiar` em `public/_headers`.

Os arquivos gerados têm marcador de origem. O comando recusa sobrescrever uma página, CSS ou JS manual sem esse marcador.

### 4. Adicionar o link de descoberta

O gerador não altera a navegação editorial do site. Depois da ativação, adicione um link discreto **Apoiar o projeto** no rodapé de `public/index.html` e, se fizer sentido, de `public/setup/index.html` e `public/404.html`. Não é necessário colocar o link no menu principal. O link deve apontar para `/apoiar` e usar o mesmo padrão de rodapé existente.

Enquanto a página estiver desativada, esse link não deve existir em nenhuma página pública.

### 5. Revisar e publicar

```bash
python3 scripts/support/apoiar.py check
python3 -m unittest discover -s tests/apoiar -v
node tests/apoiar/test_apoiar_browser.mjs
```

O teste de navegador usa o Playwright já instalado em `scripts/demo` e um artefato temporário. Ele valida as duas cópias com permissões reais de clipboard, conteúdo copiado, mensagens de sucesso, falha sem falso sucesso, seleção manual, teclado, contraste, QR Code, GitHub Sponsors e ausência de overflow em 390, 834 e 1280 px. Não é necessário publicar nem usar dados reais.

Revise desktop e mobile, teclado, foco, contraste, leitura do QR Code, links externos e console. Só então faça o commit e a publicação pelo fluxo normal do Cloudflare Pages. Este repositório não executa deploy automaticamente.

### 5.1 Política de rastreamento dos artefatos

- `site/apoiar/` e `scripts/support/` são fontes versionadas.
- `public/apoiar/`, `public/assets/apoiar.css` e `public/assets/apoiar.js` são gerados e têm marcador de origem. Eles só devem ser versionados quando a página for realmente publicada; enquanto a publicação estiver pendente, mantenha-os fora do commit para não transformar uma prévia local em conteúdo público.
- `public/sitemap.xml` e `public/_headers` recebem blocos marcados e idempotentes. Revise o diff antes de publicar.

### 6. Desativar

```bash
python3 scripts/support/apoiar.py disable
python3 scripts/support/apoiar.py check
```

O `disable` remove a página gerada, o QR, o CSS, o JS, a entrada do sitemap e o bloco de `_headers`, mas não remove links editoriais adicionados manualmente. Remova esses links antes de publicar o estado desativado.

## Segurança e privacidade

- A página ativa é estática: não processa pagamento, não recebe comprovante e não armazena dados de doadores.
- O navegador não chama GitHub, banco ou API de pagamento. Os links são navegação externa comum.
- A CSP da rota ativa é `default-src 'self'`, sem scripts de terceiros, `connect-src 'self'`, `form-action 'none'` e `frame-ancestors 'none'`.
- Não há telemetria própria na página de apoio.
- Não há `api.github.com` no CSP nem token no cliente.
- QR Code é um PNG local revisado; não é gerado no navegador nem por serviço externo.
- O botão Copia e Cola lê o payload do próprio HTML validado, nunca de uma API, parâmetro de URL ou serviço de terceiros.
- A Clipboard API exige contexto seguro. O fallback local usa um `textarea` temporário e `execCommand("copy")`; se ambos falharem, a página não anuncia sucesso e seleciona o texto para cópia manual.
- A chave Pix, o titular e os apoiadores são dados públicos por decisão editorial. Nada além disso deve entrar na configuração.

## Apoiadores públicos e GitHub Sponsors

A seção de apoiadores já aceita uma lista estática com consentimento explícito. A integração futura com o GitHub Sponsors deve preferir a geração de um snapshot durante o build/atualização, nunca uma chamada autenticada no navegador:

1. Um script autenticado, executado por workflow ou manualmente, consulta a API do GitHub Sponsors com um token de leitura.
2. O script grava um snapshot same-origin (por exemplo, `site/apoiar/supporters.json` ou um fragmento de configuração) apenas com nome, URL pública e data de início de quem autorizou a divulgação.
3. O gerador da página lê o snapshot e renderiza a lista. A página publicada não recebe token e não chama o GitHub.
4. O workflow não deve publicar automaticamente dados de apoiadores sem uma revisão de consentimento.

Essa integração não foi implementada nesta microfase. A lista atual é manual e vazia.

## `.github/FUNDING.yml`

O perfil de Sponsors existe e a página está ativa no artefato local. Este repositório publica o botão de financiamento apontando para o perfil oficial e para a página de apoio:

```yaml
github: ["contabase-app"]
custom: ["https://contabase.pages.dev/apoiar"]
```

O arquivo equivalente no repositório público do aplicativo deve ser alterado lá, seguindo o fluxo daquele repositório. Não use valores de exemplo, perfis inexistentes ou URLs de carteira.

## Fora de escopo

- Implementar cobrança, repasses, contabilidade, recibos, gestão de doadores ou armazenamento de dados fiscais.
- Consumir API autenticada do GitHub no navegador.
- Alterar o aplicativo financeiro ou seus dados.
