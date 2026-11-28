# Desenvolvimento do Toonix

Rodar e testar pelo código-fonte, sem gerar EXE.

## Primeira vez

- Windows: `setup_windows.bat` (cria `.venv313`, instala pacotes e baixa os modelos).
- Linux (Ubuntu/Debian; testado no Ubuntu 26.04 via WSL, Python 3.14): antes, uma vez,
  `sudo apt install python3-venv python3-gi gir1.2-webkit2-4.1`; depois `sh ./setup_linux.sh` (cria `.venv` com
  `--system-site-packages` para a janela usar o GTK/WebKit do sistema). Sem GTK, o app abre no navegador.

## Modos

| Modo | Windows | Linux | O que faz |
|------|---------|-------|-----------|
| Desenvolvimento | `dev_windows.bat` | `sh ./dev_linux.sh` | `python -m toonix --dev`: log DEBUG no terminal, abre o navegador, reinicia só o servidor quando um `.py` de `toonix/` muda |
| Uso normal | `start_windows.bat` | `sh ./start_linux.sh` | `python -m toonix --window`: janela própria (pywebview; WebView2 no Windows, GTK/WebKit ou Qt no Linux), sem recarga, confere modelos antes; se a janela não abrir, usa o navegador |
| Só servidor | — | — | `python -m toonix` (com `TOONIX_OPEN_BROWSER=1` abre o navegador) |

- Frontend (`client/`): não tem build. Salvou, aperte F5 no navegador; o servidor não reinicia (de propósito: os
  arquivos saem com `Cache-Control: no-cache`, então o F5 já traz a versão nova).
- Plugin da Loja (`store/plugins/`): o app NÃO lê essa pasta; ele usa a cópia instalada em `plugins/<id>/`. F5 sozinho
  não mostra a mudança. Suba a versão em `plugin.json`, rode `python -m toonix.store.build` e clique em "Update" na
  Loja do app (o plugin instalado é trocado); depois F5.
- `.env` e arquivos fora de `toonix/*.py` não reiniciam o servidor: feche e abra de novo.
- Backend (`toonix/`): salvou um `.py`, o servidor reinicia sozinho (terminal: `WatchFiles detected changes ... Reloading`).
  Um capítulo que estava sendo limpo volta como "interrompido"; retome no app (páginas prontas não são refeitas).
  Evite salvar `.py` no meio de um lote longo que você quer terminar.

## Logs e dados

- Logs: terminal e `toonix.log` na pasta de logs do usuário (abaixo; rotativo, 5 MB × 3). Nunca contêm chaves de
  API. A linha "Reloading" do modo `--dev` sai só no terminal, não no arquivo.
- Relatório de diagnóstico: Ctrl+Shift+L no app baixa `toonix-diagnostico-<data>.json` (versões, SO, modelos,
  capítulos, memória, últimas 200 linhas do log com chaves mascaradas). Rota: `GET /api/diagnostics`.
- Dados (projetos, configurações) e logs ficam na pasta do usuário: Windows `%LOCALAPPDATA%\Toonix\data` e
  `...\Toonix\logs`; Linux `~/.local/share/toonix/` (`$XDG_DATA_HOME`). Na primeira execução, a `data/` antiga da
  pasta do programa é COPIADA para lá (cada arquivo conferido por SHA-256, nada sobrescrito, nada apagado; marcador
  `.migrated-from`). Depois disso a `data/` antiga não é mais usada nem atualizada: fica como cópia de segurança.
  Se a cópia falhar, o app continua usando a `data/` antiga e registra o erro no log.
- Para testar sem tocar nos dados: `TOONIX_DATA_DIR=<pasta temporária>` e `TOONIX_LOG_DIR=<pasta temporária>`
  (sempre vencem); porta: `TOONIX_PORT`. A suíte de testes já isola tudo (`tests/conftest.py`).
- Modelos, plugins e `.env` ficam na pasta do programa (`toonix/paths.py` `app_root()`), não no diretório atual.

## Testes

- `.venv313/Scripts/python.exe -m pytest -q` (Windows) ou `.venv/bin/python -m pytest -q` (Linux).
- Medição de latência da interface: `scripts/measure_ui_latency.py`.
- Regressão "Configurações abre na hora": `scripts/ui_settings_open/README.md`.
