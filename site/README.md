# Site oficial do Toonix

Site estático em Jekyll com o tema [Minimal Mistakes](https://github.com/mmistakes/minimal-mistakes) (tema remoto),
publicado no GitHub Pages pelo workflow `.github/workflows/pages.yml`. Endereço sem domínio próprio:
`https://toonix-labs.github.io/toonix/`.

| Caminho | Conteúdo |
|---|---|
| `index.html` | Página inicial |
| `download.md` | Downloads (dados em `_data/release.yml`) |
| `docs/` | Documentação para quem usa o Toonix |
| `changelog.md`, `sobre.md`, `404.md` | Novidades, Sobre e página de erro |
| `_data/navigation.yml` | Menu superior e menu lateral da documentação |
| `_includes/` | Cartões de download e ícones do `<head>` |
| `assets/` | Estilo (cores e fonte do app), fonte Barlow, logo e capturas |

## Nova versão

Edite `_data/release.yml` com os dados da release publicada em `toonix-labs/toonix-releases` (nome, tamanho em
bytes e SHA-256 de cada arquivo) e acrescente a versão em `changelog.md`. Nada além disso muda.

## Gerar localmente

Precisa de Ruby 3 e Bundler:

```bash
cd site
bundle install
bundle exec jekyll serve      # http://127.0.0.1:4000/toonix/
```

## Tema

O site é escuro por padrão e não tem alternância de tema: skin `dark` do Minimal Mistakes (`_config.yml`) com os
tokens do tema escuro do aplicativo em `assets/css/main.scss` (carvão `#141312`, superfícies `#1f1e1c`/`#262522`,
texto `#ece8e1`, roxo `#8b5cf6` nos botões e `#a986f8` nos links). Para mudar uma cor, edite só os tokens `$tx-*`
no topo do arquivo.

## Domínio próprio (planejado: `toonix.download`, ainda NÃO configurado)

Compatibilidade conferida: o GitHub Pages aceita domínio próprio num site de projeto publicado por GitHub Actions; o
TLD `.download` é um gTLD comum. Todos os links internos usam `relative_url`, e o aplicativo não aponta para o site:
só `url` e `baseurl` em `_config.yml` dependem do endereço. O site passa a ficar na raiz do domínio (sem `/toonix/`).

Procedimento, na ordem (cada passo só quando for decidido):

1. Registrar o domínio `toonix.download` num registrador.
2. Verificar o domínio na organização, para impedir que outra conta o use no GitHub Pages: `toonix-labs` →
   Settings → Pages → Add a domain → criar o registro TXT `_github-pages-challenge-toonix-labs.toonix.download`
   que o GitHub mostrar → Verify.
3. DNS no registrador:
   - domínio raiz `toonix.download`: registros `A` para `185.199.108.153`, `185.199.109.153`, `185.199.110.153`,
     `185.199.111.153` e `AAAA` para `2606:50c0:8000::153`, `2606:50c0:8001::153`, `2606:50c0:8002::153`,
     `2606:50c0:8003::153`;
   - `www.toonix.download`: `CNAME` para `toonix-labs.github.io` (o GitHub redireciona entre a raiz e o `www`).
   - Não usar registro curinga (`*.toonix.download`).
4. No mesmo commit, em `_config.yml`: `url: "https://toonix.download"` e `baseurl: ""`; atualizar o endereço no
   topo deste README e no comentário do `_config.yml`.
5. `toonix-labs/toonix` → Settings → Pages → Custom domain: `toonix.download` → Save. Com publicação por GitHub
   Actions o arquivo `CNAME` não é usado: o domínio fica só nessa configuração.
6. Quando o certificado for emitido (pode levar até 24 h): marcar **Enforce HTTPS**.
7. Conferir: `https://toonix.download/` e as páginas internas abrem; `https://toonix-labs.github.io/toonix/`
   redireciona para o domínio novo; refazer a checagem de links.

Para voltar atrás: apagar o Custom domain em Settings → Pages e restaurar `url`/`baseurl` em `_config.yml`.

Referências oficiais: [Managing a custom domain](https://docs.github.com/en/pages/configuring-a-custom-domain-for-your-github-pages-site/managing-a-custom-domain-for-your-github-pages-site),
[Verifying your custom domain](https://docs.github.com/en/pages/configuring-a-custom-domain-for-your-github-pages-site/verifying-your-custom-domain-for-github-pages).
