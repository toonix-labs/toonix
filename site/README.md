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
