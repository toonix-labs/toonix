# Instalador do Toonix para Windows (`Toonix-Setup.exe`)

Fase M11b (2026-11-14). Fonte: `packaging/toonix.iss` (Inno Setup 6). Gerar: `packaging\build_installer.bat`
(gera `dist\Toonix` com PyInstaller e depois `dist\Toonix-Setup.exe`, ~139 MB). Precisa do Inno Setup:
`winget install -e --id JRSoftware.InnoSetup`.

## O que o instalador faz

- Instala por usuário, sem administrador (`%LOCALAPPDATA%\Programs\Toonix`); opção "para todos" pede admin.
- Português do Brasil e inglês; Windows 10/11 64 bits.
- Atalho no Menu Iniciar; atalho na área de trabalho oferecido (tarefa marcada, pode desmarcar).
- Espaço: avisa se faltar (programa + ~230 MB dos modelos).
- WebView2: se não estiver instalado, baixa o instalador oficial da Microsoft e instala em silêncio.
- Modelos de IA: página de download com progresso, velocidade e tamanho; cada arquivo conferido por SHA-256; os que
  já existem em `%LOCALAPPDATA%\Toonix\models` não são baixados de novo; ao final `Toonix.exe --setup-models`
  confere o que está lá. Cancelar volta para a página anterior sem instalar nada. Falha de rede: o Toonix é instalado
  mesmo assim e avisa como baixar depois.
- Ao final, oferece "Abrir o Toonix".

## Dados do usuário (regra do projeto)

- Tudo do usuário fica em `%LOCALAPPDATA%\Toonix` (projetos, modelos, configurações, backups, chaves, logs,
  WebView). O instalador só escreve na pasta do programa e em `models\` (sem sobrescrever).
- Atualização: o `AppId` é fixo, então um instalador novo atualiza a mesma instalação; fecha o Toonix se estiver
  aberto; os dados não são tocados.
- Desinstalação: remove a pasta do programa, atalhos e registro. Depois pergunta se deve remover também os dados
  (padrão "Não"). No modo silencioso (`/VERYSILENT`) os dados são SEMPRE mantidos.
- Atualização pelo próprio Toonix (M12b3b): `/TOONIXPID=<pid>` espera esse Toonix fechar antes de copiar;
  `/TOONIXRELAUNCH=1` reabre o Toonix só se a instalação terminou bem. Detalhes em `docs/UPDATES.md`.

## Verificado (2026-11-14, Windows 10)

- Instalação silenciosa numa pasta temporária (33 s): arquivos, atalhos (Menu Iniciar e área de trabalho), registro
  de desinstalação (Toonix 0.1.0), modelos baixados com SHA-256 igual ao oficial; WebView2 já presente → pulado.
- App aberto pelo atalho do Menu Iniciar: janela, pastas `data`, `logs`, `models`, `webview` criadas no lugar certo.
- Reinstalação por cima (atualização): arquivo de dados preservado, modelos intocados, nenhum download repetido.
- Desinstalação silenciosa: programa, atalhos e registro removidos; dados mantidos.

## Não verificado

- Caminho "Sim, remover meus dados" na desinstalação interativa (o clique automático foi bloqueado pela política de
  permissões; precisa de teste manual).
- Telas interativas do assistente (só o modo silencioso foi executado), instalação "para todos" (admin), máquina sem
  WebView2, Windows 11, SmartScreen/antivírus (instalador e `.exe` não assinados), retomada de download parcial (o
  download recomeça do zero).
