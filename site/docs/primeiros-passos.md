---
title: "Primeiros passos"
permalink: /docs/primeiros-passos/
excerpt: "Do primeiro capítulo à exportação."
---
## 1. Abrir um capítulo

1. Abra o Toonix. A primeira tela é **Projetos**.
2. Aperte **+ Novo projeto**.
3. Na área **Limpeza**, clique em **Escolher pasta do capítulo** e selecione a pasta com as páginas. Também dá para
   arrastar a pasta para a janela. São aceitas imagens PNG, JPG, WEBP e BMP, em qualquer quantidade. As páginas são
   ordenadas pelo nome, de forma natural (`2` antes de `10`).

O projeto é salvo automaticamente. Veja [Projetos]({{ '/docs/projetos/' | relative_url }}).

## 2. Limpeza por IA

Com **Encontrar texto automaticamente** ligado, o Toonix detecta o texto dos balões e limpa uma página de cada vez,
no seu computador. A barra de progresso do capítulo mostra quantas páginas já foram limpas.

- **Remover onomatopeias e legendas** também limpa o texto desenhado direto sobre a arte. Em fundo liso, só as
  letras são apagadas; sobre a arte, a região é refeita pela IA.
- Uma página que falhar fica como a original e aparece na lista de falhas. **Tentar de novo as páginas com falha**
  limpa só essas páginas outra vez.

{% include figure image_path="/assets/images/screens/compare.webp" alt="Editor do Toonix com a página original e a limpa em comparação lado a lado." caption="Revisão em comparação lado a lado: a página original e a limpa." %}

## 3. Revisar

- **Anterior** e **Próxima** passam as páginas.
- **Mostrar original** alterna entre a página original e a limpa. O botão **Lado a lado** da revisão abre a comparação lado a lado, com as duas juntas
  (não confunda com a área de trabalho **Lado a lado**, que junta limpeza e plugin).
- **Ler capítulo** mostra todas as páginas em sequência, como o leitor vai ver.
- Para corrigir, use as ferramentas do capítulo: **Reparar** devolve os pixels originais onde a limpeza errou, e a
  **Reconstrução por IA** refaz o que você pintar. Lista completa em
  [Ferramentas e atalhos]({{ '/docs/ferramentas/' | relative_url }}).

## 4. Processar o capítulo inteiro (opcional)

Com o plugin de Tradução instalado, **Processar capítulo** faz tudo em segundo plano: lê, traduz, limpa, posiciona
e letreira todas as páginas. Escolha o motor e os idiomas em **Configurações → Tradução**. No fim, o Toonix lista só as
páginas que precisam de você, separadas por gravidade, cada uma com um botão para abri-la.

Mais em [Tradução e letreiramento]({{ '/docs/traducao/' | relative_url }}).

## 5. Exportar

- **Baixar o ZIP do capítulo depois da revisão:** o ZIP traz as páginas limpas, as originais das páginas que
  falharam e um relatório (`report.json`).
- **Exportar como tiras longas:** junta o capítulo em imagens altas, em PNG sem perda ou JPG. Escolha um número
  de páginas por tira, um número de tiras ou uma altura máxima.
