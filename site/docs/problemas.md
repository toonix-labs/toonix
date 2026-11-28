---
title: "Solução de problemas"
permalink: /docs/problemas/
excerpt: "Problemas comuns e como resolver."
---
## O Windows avisa que o instalador não é reconhecido (SmartScreen)

O instalador ainda não tem assinatura digital. Confira a soma SHA-256 do arquivo com a da
[página de download]({{ '/download/' | relative_url }}). Se for igual, escolha **Mais informações → Executar assim
mesmo**.

## Os modelos de IA não foram baixados na instalação

Se a rede falhar durante a instalação, o Toonix é instalado mesmo assim e avisa como baixar os modelos depois.
Os arquivos que já existem não são baixados de novo, e cada arquivo é conferido pela soma SHA-256. No Linux, a
opção `--setup-models` baixa e confere os modelos.

Sem o modelo LaMa, o Toonix usa a limpeza do OpenCV, que é mais rápida, mas menos confiável em arte detalhada e
em degradês.

## Um texto não foi limpo, ou foi limpo o que não devia

O detector pode errar em onomatopeias muito estilizadas, pintadas como parte da arte, e em artes muito diferentes
do comum. Revise as páginas:

- Texto que ficou: pinte por cima com a **Reconstrução por IA** (`A`) ou o **Laço de IA** (`L`). Em balão liso,
  use a **Cor da tinta** (`D`).
- Área apagada por engano: use **Reparar** (`R`) para trazer de volta os pixels originais.

## Balões grandes ficam borrados

A IA de reconstrução trabalha em blocos de 512 × 512 pixels, então regiões muito grandes perdem detalhe. Limpe
áreas grandes em várias pinceladas menores.

## Uma página falhou no capítulo

A página que falha continua como a original e aparece na lista de falhas. O resto do capítulo segue normalmente.
Aperte **Tentar de novo as páginas com falha** para limpar só essas páginas outra vez.

## O computador fica lento durante a limpeza

Em **Configurações → Desempenho**, escolha a velocidade de processamento **Eco**: ela usa cerca de um quarto da CPU. Os modelos
de IA saem da memória sozinhos depois de alguns minutos parados; **Liberar memória agora** libera na hora.

## No Linux, o Toonix abre no navegador e não numa janela

A janela própria precisa do WebKitGTK do sistema: instale `libwebkit2gtk-4.1-0` e `gir1.2-webkit2-4.1`. Sem
ele, o Toonix usa o navegador com a mesma interface.

## No Linux, o AppImage não abre

Confira se o arquivo pode ser executado (`chmod +x`). Em sistemas sem FUSE, rode com
`APPIMAGE_EXTRACT_AND_RUN=1 ./Toonix-<versão>-x86_64.AppImage`.

## Onde ficam os registros (logs)

| Sistema | Pasta |
|---|---|
| Windows | `%LOCALAPPDATA%\Toonix\logs` |
| Linux | `~/.local/share/toonix/logs` |

O arquivo é o `toonix.log`. Antes de compartilhar um registro com alguém, confira o conteúdo.

## Ainda com problema?

Abra uma issue no [repositório do código-fonte](https://github.com/toonix-labs/toonix/issues) com o sistema, a
versão do Toonix e os passos para reproduzir. Não inclua chaves de API nem páginas que você não pode compartilhar.
