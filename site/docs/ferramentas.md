---
title: "Ferramentas e atalhos"
permalink: /docs/ferramentas/
excerpt: "Ferramentas de retoque, áreas de trabalho, desempenho e teclas de atalho."
---
## Ferramentas do capítulo

Ficam na paleta flutuante de **Ler capítulo** e da comparação lado a lado da revisão, e funcionam direto nas páginas do capítulo.
Clicar de novo numa ferramenta desliga a ferramenta.

| Tecla | Ferramenta | O que faz |
|---|---|---|
| `H` | Mão | Arrasta para rolar. Também funciona sem ferramenta ou com o botão do meio do mouse. |
| `R` | Reparar | Pinta de volta os pixels originais onde a limpeza errou. **Salvar reparos** grava no capítulo. |
| `A` | Reconstrução por IA | A IA local (LaMa) refaz só a área pintada: objetos, marcas d'água, restos de texto. |
| `L` | Laço de IA | Desenhe em volta de uma marca d'água ou objeto; a IA refaz o interior. |
| `D` | Cor da tinta | Preenche restos em balões lisos com uma cor, sem IA. `Alt`+clique pega a cor. |
| `I` | Conta-gotas | Copia a cor de um pixel (#hex) e define a cor da tinta. |
| `Shift`+clique | Linha reta | Liga ao clique anterior (Reparar, IA, Tinta). |
| `Ctrl+Z` / `Ctrl+Shift+Z` (`Ctrl+Y`) | Desfazer / refazer | Edições da página salvas no servidor local, até 20 passos por página. |

Ao escolher a Reconstrução ou o Laço, o Toonix já carrega o modelo de IA e o mantém pronto enquanto a ferramenta
estiver selecionada. Assim cada pincelada leva cerca de 2 segundos.

## Editor de página

Para uma página só, o editor tem **Pincel** e **Borracha** para a máscara manual (o branco é limpo), além de Mão,
Reparar, Reconstrução por IA e Conta-gotas. A tecla `M` mostra ou esconde a máscara manual.

## Áreas de trabalho

| Atalho | Área | Tela |
|---|---|---|
| `Alt+1` | Limpeza | só o limpador |
| `Alt+2` | Plugins | só o plugin aberto (a limpeza pausa) |
| `Alt+3` | Lado a lado | limpador e plugin, metade cada |

## Desempenho

- **Velocidade de processamento:** *Eco* (prioridade baixa, um quarto da CPU), *Equilibrado* (padrão) ou
  *Rápido* (duas passagens de IA ao mesmo tempo, cerca de 20% mais rápido; deixa duas linhas da CPU livres).
- Os modelos de IA saem da memória depois de alguns minutos parados e voltam sozinhos quando precisar.
  **Liberar memória agora** libera na hora.
- **Layout** (barra superior) ajusta o tamanho da interface e a largura dos painéis. As bordas dos painéis também
  podem ser arrastadas.
- O botão da lua, na barra superior, alterna entre o modo claro e o escuro.

## Configurações

O botão de engrenagem, no canto direito da barra superior, abre as Configurações. Entre outras opções:

- **Geral → Interface → Modo da interface:** *Automático* (padrão) esconde as opções técnicas de limpeza;
  *Avançado* mostra todas.
- **Tradução:** motor, idiomas, modelos offline, glossário e memória de tradução. Veja
  [Tradução e letreiramento]({{ '/docs/traducao/' | relative_url }}).
- **Provedores de IA:** chaves de API dos provedores de tradução.
- **Limpeza · OCR:** motor de OCR e OCR com IA (opcional).
- **Desempenho:** velocidade de processamento e **Liberar memória agora**.
- **Atualizações · celular:** **Verificar agora** procura uma versão nova; acesso pelo celular.
- **Plugins:** escopo e permissões de cada plugin. Plugins de fora da Loja só com **Permitir plugins de fora da
  Loja** ligado.

## Acesso pelo celular

**Configurações → Atualizações · celular → Acesso pelo celular** libera o Toonix para o celular na sua rede de casa, por um link de
pareamento com QR code. Vem desligado. O acesso se desliga sozinho depois do tempo escolhido (de 1 a 12 horas).
Pelo celular não é possível mudar configurações, chaves, atualizações, Loja, plugins, fontes nem modelos.
