# Regressão: Configurações abre na hora vindo de Plugins / Lado a lado (Fase M3)

O plugin de teste `slow-hide` demora 3 s no `hide()`, como o plugin de tradução salvando texto pendente.
Antes da correção (`client/modules/workspace.js`, serviços `uiOnly`), Configurações levava ~3000 ms; depois, 10–25 ms.

1. Servidor com dados temporários (Git Bash; não toca em `data/`):

       T=$(mktemp -d); mkdir -p $T/data; echo '{"allow_sideload": true}' > $T/data/app-settings.json
       TOONIX_PORT=5794 TOONIX_DATA_DIR=$T/data TOONIX_LOG_DIR=$T/logs \
       TOONIX_PLUGINS_DIR=scripts/ui_settings_open/plugins .venv313/Scripts/python.exe -m toonix

2. Em outro terminal, abra `http://127.0.0.1:5794/` num navegador controlado pelo Playwright e chame a função
   padrão de `check.mjs` com a `page` (requer `npm install playwright`):

       node -e "import('playwright').then(async ({ chromium }) => { const b = await chromium.launch(); const p = await b.newPage(); await p.goto('http://127.0.0.1:5794/'); const run = (await import('./scripts/ui_settings_open/check.mjs')).default; console.log(JSON.stringify(await run(p))); await b.close(); })"

Esperado: `settings_ms` < 300 em `plugins` e `split`; `cleaning_paused_after` = false (a limpeza volta a rodar).
