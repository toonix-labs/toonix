# Build do Toonix para Linux: pasta, AppImage e .deb

Fases M10b (pasta) e M11c (AppImage/.deb), 2026-11-14. Mesmo `packaging/toonix.spec` do Windows.

## Onde gerar (importante para a compatibilidade)

Gere numa base ANTIGA: Ubuntu 22.04 (glibc 2.35). O binário roda em distribuições com glibc igual ou mais nova
(Ubuntu 22.04+, Debian 12+, Kali rolling, Linux Mint 21+, Pop!_OS 22.04+…). Gerado numa distro nova, só roda nas
novas. Nesta máquina a base é uma distro WSL separada `Ubuntu-22.04` (`wsl --install -d Ubuntu-22.04 --no-launch`;
os comandos rodam como root dentro dela, em `/root/toonix-build`, fora do repositório).

## Gerar

1. Uma vez, na base:
   `sudo apt install python3-venv python3-dev python3-gi gir1.2-webkit2-4.1 libwebkit2gtk-4.1-0 build-essential git
   wget libfuse2 dpkg-dev desktop-file-utils` e, num clone do repositório, `sh ./setup_linux.sh`.
2. `sh packaging/build_linux.sh` → `dist/Toonix/Toonix` (pasta, ~600 MB).
3. `sh packaging/build_appimage.sh` → `dist/Toonix-<versão>-x86_64.AppImage` (~218 MB). Baixa o `appimagetool` 1.9.0
   para `build/` na primeira vez e mostra o SHA-256 dele.
4. `sh packaging/build_deb.sh` → `dist/toonix_<versão>_amd64.deb` (~184 MB).

`dist/` e `build/` ficam fora do Git.

## Fontes vindas do Windows: finais de linha (CRLF)

Problema (visto na M12b3c2, 2026-11-15): os fontes levados do Windows para a base Linux com `git archive` (ou
copiados de um checkout do Windows) chegam com `.sh` e `packaging/toonix.desktop` em CRLF. O `sh` falha nos
scripts e o `appimagetool` recusa o `.desktop` ("file contains at least one line ending with a carriage return").

Causa: o Git para Windows vem com `core.autocrlf=true` (configuração do sistema) e o repositório não tem
`.gitattributes`. No índice os arquivos estão em LF; a conversão para CRLF acontece na saída (`git archive`,
checkout). Builds feitos a partir de um clone no próprio Linux (ou em CI Linux) não têm o problema.

Reproduzir (Git Bash no Windows):

    git archive HEAD packaging/build_linux.sh | tar -xO | file -
    # "... with CRLF line terminators"

Procedimento correto, em ordem de preferência:
1. Clonar o repositório dentro da base Linux (`git clone` no WSL `Ubuntu-22.04`) e gerar dali.
2. Exportar do Windows sem conversão: `git -c core.autocrlf=false archive HEAD | tar -x -C <destino>`.
3. Já copiou com CRLF: na cópia (nunca no repositório),
   `find . -name '*.sh' -o -name '*.desktop' | xargs sed -i 's/\r$//'`.

Conferir antes de gerar: `file packaging/*.sh packaging/toonix.desktop setup_linux.sh` não deve citar CRLF.

## GTK e WebKit vêm do sistema (decisão da M11c)

O `toonix.spec`, no Linux, NÃO empacota a pilha gráfica do sistema de build (GTK, GLib, Pango, Cairo, X11/Wayland,
WebKitGTK, `libstdc++`, `libgcc_s`, `libmount` etc.): elas vêm da distribuição do usuário, sempre na mesma versão
entre si. Misturar cópias antigas com as do sistema quebrava a janela no Ubuntu 26.04 (`libmount` e `libstdc++`
antigos). Ficam no pacote: Python, os motores (ONNX Runtime, CTranslate2, OpenCV com as próprias bibliotecas) e o
`libgirepository-1.0` (o PyGObject empacotado precisa dele; distros novas só trazem a 2.0).

Requisitos na máquina do usuário:
- Janela própria: `libwebkit2gtk-4.1-0` e `gir1.2-webkit2-4.1` (o `.deb` instala como "Recommends").
- Sem WebKitGTK: o Toonix abre no navegador (mesma interface).

## Usar

| Pacote | Como |
|--------|------|
| AppImage | `chmod +x Toonix-*.AppImage` e abrir. Sem FUSE: `APPIMAGE_EXTRACT_AND_RUN=1 ./Toonix-*.AppImage` |
| .deb | `sudo apt install ./toonix_*_amd64.deb` → comando `toonix`, entrada "Toonix" no menu, ícone |
| Ambos | `--setup-models` baixa os modelos em `~/.local/share/toonix/models`; `--browser` abre no navegador |

Dados do usuário ficam em `~/.local/share/toonix` (`$XDG_DATA_HOME`). Instalar, atualizar, remover ou `purge` do
`.deb` nunca mexem nessa pasta; o AppImage não instala nada.

## Verificado (2026-11-14, WSLg)

- Ubuntu 22.04 (glibc 2.35, build): AppImage — `--setup-models`, janela, `POST /api/clean` com `lama-onnx` (texto
  removido), fechar → código 0. `.deb` — instala com dependências, `toonix` abre a janela, `.desktop` válido,
  `purge` remove `/opt/toonix` e `/usr/bin/toonix` e MANTÉM `~/.local/share/toonix`.
- Ubuntu 26.04 (glibc 2.43, GTK/WebKit novos, sem FUSE): AppImage — janela renderizada (captura), fechar → código 0.
  `.deb` — dependências resolvidas (`apt-get install -s`; instalação real exige sudo).
- Windows: o mesmo spec continua gerando o `Toonix.exe` (o filtro só age no Linux).

## Não verificado

- Kali, Debian, Mint, Fedora/Arch (Fedora/Arch não usam `.deb`; o AppImage deve servir se tiverem glibc ≥ 2.35 e
  WebKitGTK 4.1). Linux físico, GPU, Wayland nativo sem WSLg.
- Assinatura dos pacotes (a M12 cuida da verificação de atualizações).
- Sem Secret Service (keyring), as chaves vão para o arquivo privado em `data/secrets` (fallback previsto).
