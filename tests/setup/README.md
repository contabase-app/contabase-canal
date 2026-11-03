# Testes da central de instalação

## Testes estáticos e de segurança

Executam a validação do HTML, dos links, do CSP, do manifesto, dos wrappers e dos scripts locais de secrets:

```bash
python3 -m unittest discover -s tests/setup -v
```

Os testes de secrets extraem o comando diretamente de `public/setup/index.html`, executam em diretórios temporários e verificam:

- formato e comprimento dos três segredos;
- permissões `0600`;
- preservação de valores válidos;
- substituição de placeholders e valores inválidos;
- rejeição de chaves duplicadas, arquivo ausente e symlink;
- ausência de valores no stdout/stderr;
- remoção idempotente do token.

Nenhum segredo real é usado.

## Teste de navegador

Pré-requisitos:

```bash
npm install --prefix scripts/demo
npx playwright install chromium
```

Execução:

```bash
node tests/setup/test_setup_browser.mjs
```

O teste sobe um servidor estático local, valida Home e `/setup`, alterna métodos, testa Local/LAN/Proxy, valida erros, copia o Compose, executa `docker compose config --quiet` nos YAMLs gerados, simula manifesto indisponível, simula atualização dos canais Beta e Stable (versão, data e nomes), testa teclado, dark mode, `/bootstrap.html` e a página 404.

O teste usa apenas dados sintéticos e não executa instalação real.
