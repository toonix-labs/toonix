---
title: "Tradução e letreiramento"
permalink: /docs/traducao/
excerpt: "O plugin oficial de Tradução: OCR, motores offline, provedores de IA e roteiros."
---
A tradução é feita pelo plugin oficial **Tradução**, instalado pela **Loja** do Toonix.

## Instalar o plugin

1. Abra a **Loja** na barra superior.
2. No cartão **Tradução**, aperte **Instalar**. O Toonix confere o pacote (SHA-256) antes de instalar.
3. Abra a área **Plugins** (ou **Lado a lado**, para ver a limpeza e o plugin juntos).

A Loja mostra só plugins de publicadores oficiais.

{% include figure image_path="/assets/images/screens/store.webp" alt="Loja do Toonix com o cartão do plugin Tradução, o que ele inclui e as permissões que pede." caption="O plugin Tradução na Loja, com as permissões que ele pede." %}

## Áreas de trabalho

| Área | Tela | Limpeza por IA | Plugin |
|---|---|---|---|
| **Limpeza** | só o limpador | roda | parado |
| **Plugins** | só o plugin | pausada | roda |
| **Lado a lado** | limpador e plugin | roda | roda |

Na área Plugins, a limpeza automática pausa e não usa CPU até você sair.

## Traduzir um capítulo

O menu **Traduzir** do plugin tem as opções principais:

- traduzir a página visível: lê cada balão (OCR), traduz e coloca o texto no balão;
- traduzir todas as páginas do capítulo, pulando as que já foram feitas;
- traduzir tudo de novo com o idioma e o motor escolhidos agora.

O texto traduzido é ajustado ao espaço livre dentro do balão. Cada caixa de texto pode ser movida,
redimensionada e estilizada: fonte, tamanho (ou ajuste automático), negrito, itálico, caixa-alta, cor e contorno.
**Ler capítulo** mostra as páginas finais sem os contornos de edição.

{% include figure image_path="/assets/images/screens/read.webp" alt="Página com o balão traduzido para o português no plugin de Tradução." caption="Balão traduzido offline, do inglês para o português." %}

## Motores de tradução

Escolha o motor em **Configurações → Tradução**.

| Motor | Onde roda | Idiomas | Download |
|---|---|---|---|
| **Argos Translate** (padrão) | offline, CPU | inglês → português (Brasil) | 63 MB |
| OPUS-MT leve | offline, CPU | inglês → português (Brasil) | 78 MB |
| OPUS-MT grande | offline, CPU | inglês → português (Brasil) | 227 MB |
| Online (Google, com MyMemory de reserva) | internet | qualquer → qualquer | — |

Os motores offline não precisam de GPU, conta nem API paga. Nada é baixado sozinho: na primeira vez, o Toonix
pergunta antes de baixar o modelo e mostra o tamanho. Para baixar, remover ou testar os modelos, use
**Configurações → Tradução → Tradução · modelos offline**.

Os motores offline traduzem só do inglês. Para coreano, japonês ou chinês, use o motor Online ou um provedor de IA.

### Glossário

Cadastre nomes e termos em **Configurações → Tradução → Tradução · glossário**. Os termos são
trocados pela sua tradução antes de traduzir. O glossário também vale para o motor Online.

## Provedores de IA (chave própria)

Em **Configurações → Provedores de IA → Provedores de tradução**, você pode usar a sua própria chave de API: OpenAI (ou qualquer
servidor compatível), Anthropic Claude, Google Gemini, DeepSeek, OpenRouter, NVIDIA e Google Cloud Translation.
O provedor recebe só as linhas a traduzir, com os termos do glossário e um pouco de contexto das páginas
anteriores.

A chave fica no cofre do sistema (Gerenciador de Credenciais do Windows ou chaveiro do Linux) quando ele existe.
Ela nunca vai para o arquivo do projeto, para os registros nem para a interface.

## Roteiro de tradução

Se a tradução já está pronta num arquivo de texto, carregue o roteiro (`.txt`) e aperte **Posicionar automaticamente**:
cada linha vai para um balão, na ordem de leitura. O formato é compatível com Manga Cleaner e Manga Translate
Studio:

```text
<translation>
Image 1 [001.png]
- Primeiro balão
- Segundo balão//com quebra de linha manual
-                (vazio: deixa este balão em branco)
</translation>
```

**Modelo de roteiro** baixa um roteiro vazio, com um `-` para cada balão detectado, para mandar a quem vai
traduzir.

## Fontes

O Toonix traz oito fontes gratuitas de letreiramento de quadrinhos e mangá. Para usar outra fonte, importe um
arquivo `.ttf`, `.otf` ou `.woff` no editor de tradução, com o botão **+ Fonte**.

## OCR

O texto original de cada balão é lido pelo RapidOCR, que roda offline. O leitor padrão lê texto latino (inglês) e
chinês. Para coreano, japonês e chinês há leitores opcionais, baixados em **Configurações → Tradução → Leitura de
texto (OCR) · coreano, japonês, chinês** (13 MB para coreano, 74 MB para chinês e japonês). Eles são usados quando o idioma de
origem é um desses. Revise as linhas lidas antes de traduzir: você pode mover, redimensionar, apagar e desenhar
caixas, e corrigir o texto de qualquer linha.

O **OCR com IA** (**Configurações → Limpeza · OCR → OCR (leitura do texto)**) é opcional e vem desligado. Quando ligado, relê só as regiões
que o OCR local leu mal, enviando recortes dessas regiões ao provedor de IA escolhido, com a sua chave. As leituras
voltam como sugestões. Desligado, nenhuma imagem sai do seu computador.
