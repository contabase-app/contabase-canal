# Fonte da página `/apoiar`

Este diretório fica fora de `public/` de propósito. Nada aqui é publicado pelo Cloudflare Pages enquanto o recurso estiver desativado.

- `index.html`: template com tokens preenchidos pelo gerador.
- `apoiar.css`: estilo copiado para `public/assets/apoiar.css` somente na ativação.
- `apoiar.js`: cópia do BR Code/chave, fallback de clipboard e feedback acessível; copiado para `public/assets/apoiar.js` somente na ativação.
- `config.example.json`: esquema vazio; não use para ativar.
- `config.json`: destinos oficiais confirmados; contém apenas dados públicos. O `pix.br_code` é o BR Code completo (PIX Copia e Cola), idêntico ao payload do QR e validado por CRC16 e chave.
- `pix-qr.png`: QR Code Pix estático revisado. O gerador decodifica o PNG e compara o conteúdo com `pix.br_code` antes de ativar.

O procedimento completo, incluindo validação de destinos, QR Code, apoiadores e desativação, está em [`docs/apoiar.md`](../../docs/apoiar.md).

Comandos rápidos:

```bash
python3 scripts/support/apoiar.py status
python3 scripts/support/apoiar.py check
python3 scripts/support/apoiar.py preview --output /tmp/apoiar-preview --force
python3 scripts/support/apoiar.py enable --config site/apoiar/config.json
python3 scripts/support/apoiar.py disable
```
