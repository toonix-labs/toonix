---
title: "Perguntas frequentes"
permalink: /docs/faq/
excerpt: "Respostas rápidas sobre o Toonix."
---
## O Toonix é um site ou um programa?

É um programa para computador. Você instala no Windows ou no Linux e ele abre numa janela própria. Este site só
apresenta o Toonix e leva aos downloads.

## Minhas páginas são enviadas para a internet?

Não para limpar. A limpeza, o OCR e a tradução offline rodam no seu computador. Só usam a rede as opções que
você escolher: o motor de tradução Online ou um provedor de IA com a sua própria chave, que recebem apenas o texto
a traduzir, nunca as imagens. A única exceção é o OCR com IA (**Configurações → Limpeza · OCR → OCR (leitura do texto)**), opcional e
desligado por padrão: ele envia ao provedor só recortes das regiões que o OCR local leu mal. A verificação de atualizações também só acontece quando você aperta
**Verificar agora**.

## Preciso de internet?

Só para baixar o programa e os modelos de IA, uma vez. Depois disso, a limpeza funciona offline. Os motores de
tradução offline também, depois de baixados.

## Preciso de uma placa de vídeo?

Não. Os pacotes de instalação usam o processador (CPU). Rodando pelo código-fonte, o Toonix usa uma GPU NVIDIA
(CUDA) quando encontra uma compatível e volta para a CPU se não der.

## Quantas páginas posso abrir de uma vez?

Não há limite fixo: um capítulo com 10, 1.000 ou 5.000 imagens é processado em ordem. A memória usada depende do
tamanho de cada página, não do número de páginas.

## Quais formatos de imagem são aceitos?

PNG, JPG, WEBP e BMP.

## Para quais idiomas ele traduz?

Os motores offline traduzem do inglês para o português do Brasil. O motor Online e os provedores de IA aceitam
outros pares de idiomas. Veja [Tradução e letreiramento]({{ '/docs/traducao/' | relative_url }}).

## Funciona no macOS?

Não há pacote para macOS. O código-fonte traz scripts para rodar o Toonix com Python, descritos no
[README do repositório](https://github.com/toonix-labs/toonix#readme).

## Funciona no celular?

Não há aplicativo para celular. Com o **Acesso pelo celular** ligado em **Configurações → Atualizações · celular**, dá para usar o Toonix do
computador pelo navegador do celular, na mesma rede de casa.

## Como atualizo?

Em **Configurações → Atualizações · celular → Atualizações → Verificar agora**. Veja [Instalação]({{ '/docs/instalacao/' | relative_url }}#atualizar).

## Onde ficam meus projetos?

Na pasta de dados do Toonix: `%LOCALAPPDATA%\Toonix` no Windows e `~/.local/share/toonix` no Linux. Remover ou
atualizar o programa não apaga essa pasta.
