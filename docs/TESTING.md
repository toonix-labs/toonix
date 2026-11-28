# Testes do Toonix

## Local

- Windows: `.venv313/Scripts/python.exe -m pytest -q`. Linux: `.venv/bin/python -m pytest -q`.
- Dependências de teste: `pip install -r tests/requirements-dev.txt onnxruntime`.
- A suíte isola tudo em pastas temporárias (`tests/conftest.py`): nunca toca em `data/`, na pasta do usuário
  (`%LOCALAPPDATA%\Toonix`, `~/.local/share/toonix`), no cofre de chaves nem nos modelos baixados.
- Provedores de IA são sempre simulados (mocks); nenhuma chamada real.

## CI (GitHub Actions)

`.github/workflows/ci.yml`, em todo push e pull request, sem segredos (`permissions: contents: read`):

| Matriz | Passos |
|--------|--------|
| `windows-latest`, `ubuntu-latest` × Python 3.13, 3.14 | instalar dependências; importar e subir o app (`/api/health`); `python -m toonix.store.build --check`; `pytest -q` |

Os modelos de IA não são baixados no CI (os testes usam detectores e inpainting falsos).

## O que o CI NÃO cobre (exige máquina real)

- Janela própria (`--window`): WebView2 no Windows, GTK/WebKit no Linux. Verificada à mão em 2026-11-14
  (Windows 10; Ubuntu 26.04 no WSLg).
- Limpeza com os modelos reais (LaMa, detector), desempenho, GPU (NVIDIA CUDA; AMD não acelera), pouca RAM, HDD.
- Instalador, atualizador, desinstalação (fases M10–M12).
- Provedores de tradução reais com chaves do usuário.

## Ferramentas de verificação manual

- Latência das rotas sob carga: `scripts/measure_ui_latency.py`.
- Configurações abrem na hora vindo de Plugins: `scripts/ui_settings_open/README.md`.
