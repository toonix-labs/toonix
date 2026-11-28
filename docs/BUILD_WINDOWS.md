# Build do Toonix para Windows (pasta, sem instalador)

Fase M10a2 (2026-11-14). O instalador gráfico é a fase M11.

## Gerar

1. Uma vez: `setup_windows.bat` (cria `.venv313`).
2. `packaging\build_windows.bat` → instala `packaging/requirements-build.txt` (PyInstaller, só para build) e gera
   `dist\Toonix\Toonix.exe` (pasta com ~416 MB: Python, ONNX Runtime, CTranslate2, OpenCV, WebView). Leva ~1 min.
   `dist/` e `build/` ficam fora do Git.

## Usar

| Comando | O que faz |
|---------|-----------|
| `Toonix.exe` | Abre o Toonix na janela própria (WebView2) |
| `Toonix.exe --setup-models` | Baixa e confere os modelos de IA (~210 MB) em `%LOCALAPPDATA%\Toonix\models` e sai (o instalador vai chamar isto) |
| `Toonix.exe --browser` | Servidor + navegador padrão, sem janela |

- Nada é gravado na pasta do programa: dados, logs, modelos, plugins e o armazenamento do WebView ficam em
  `%LOCALAPPDATA%\Toonix` (`toonix/paths.py`). A pasta `dist\Toonix` pode ficar em local somente leitura.
- Sem os modelos, o app abre: o detector baixa na primeira limpeza automática e a limpeza usa OpenCV até o LaMa
  ser baixado (`--setup-models`).
- EasyOCR não pode ser instalado no app empacotado (a tela responde com aviso; RapidOCR embutido continua).

## Verificado (2026-11-14, Windows 10, `LOCALAPPDATA` temporário, PATH sem Python)

- `--setup-models`: 2 modelos baixados e conferidos (23 s).
- Janela "Toonix" do processo `Toonix.exe`, ícone T. na barra de título e de tarefas, interface renderizada.
- `POST /api/clean` com página sintética: `lama-onnx`, texto removido do balão.
- Fechar a janela encerra o processo e o servidor.

## Janela que não abre

Se a janela não aparecer em 90 s (`TOONIX_WINDOW_TIMEOUT`), o Toonix registra o erro no log, para o servidor, mostra um
aviso e encerra com código 3: nunca fica um servidor rodando sem interface (`toonix/desktop.py`). Se o próprio
componente gráfico derrubar o processo, o servidor cai junto.

## Não verificado

- Máquina limpa de verdade (sem Python instalado nem WebView2 atualizado), antivírus/SmartScreen (o `.exe` não é
  assinado), Windows 11. Ficam para a M11 (instalador).
