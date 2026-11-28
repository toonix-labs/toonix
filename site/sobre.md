---
title: "Sobre o Toonix"
classes: wide
permalink: /sobre/
excerpt: "O propósito do Toonix e onde encontrar o projeto."
---
## O propósito

Traduzir um webtoon dá trabalho antes mesmo da tradução: é preciso apagar o texto original de cada balão sem
estragar a arte, página por página, em capítulos que podem ter dezenas de imagens longas. O Toonix existe para
tirar esse trabalho repetitivo do caminho e deixar o tempo para o que precisa de uma pessoa: revisar, traduzir
bem e letrear.

## A proposta

- **Um aplicativo de mesa, no seu computador.** A limpeza, o OCR e a tradução offline rodam localmente. As
  páginas são processadas no seu computador. Só o OCR com IA, opcional e desligado por padrão, envia ao provedor
  que você configurar recortes das regiões que o OCR local leu mal, nunca as páginas inteiras.
- **Do capítulo inteiro à página.** A IA faz o grosso; as ferramentas de retoque cuidam do que ela errou.
- **Você escolhe a tradução.** Motores offline gratuitos, um motor online ou um provedor de IA com a sua própria
  chave.
- **Extensível com segurança.** Plugins oficiais pela Loja, com o pacote conferido antes de instalar.

## Toonix Labs

O Toonix é desenvolvido pela Toonix Labs. Os canais públicos oficiais são os repositórios no GitHub:

| Repositório | Para quê |
|---|---|
| [toonix-labs/toonix](https://github.com/toonix-labs/toonix) | Código-fonte público do Toonix e este site. |
| [toonix-labs/toonix-releases](https://github.com/toonix-labs/toonix-releases) | Versões oficiais: instaladores, pacotes e manifestos de atualização. |

Baixe o Toonix só desses endereços. O atualizador do próprio Toonix também usa o repositório de versões e confere
a assinatura de cada versão.

## Componentes de terceiros

O Toonix usa modelos e bibliotecas abertas, entre eles o LaMa (reconstrução de imagem), um detector de balões
RT-DETR, o RapidOCR, o ONNX Runtime, o OpenCV, o CTranslate2 e modelos OPUS-MT e Argos Translate. As licenças
estão em
[`docs/model-licenses.md`](https://github.com/toonix-labs/toonix/blob/main/docs/model-licenses.md), no
repositório do código-fonte. A fonte deste site e da interface é a Barlow (SIL Open Font License).
