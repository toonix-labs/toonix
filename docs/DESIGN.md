# Toonix — Sistema de design "Prancheta"

> Documento de identidade visual do Toonix Editor (2026-11-21). Formato baseado no padrão DESIGN.md
> (atmosfera, cores, tipografia, componentes, layout, profundidade, regras, responsivo).
> Este arquivo descreve **como o Toonix deve parecer**. Implementado em 2026-11-22 e revisado pelo
> **design minimalista** (2026-11-24/25): base neutra papel/carvão, uma só família (Barlow), sem
> caixa-alta, escala 4/8/16/24, caixas de seleção no lugar de interruptores, editor em três faixas, dicas próprias e
> Dicionário de ferramentas. Onde este texto e o código divergirem, vale `client/theme.css`.
> Marcas antigas **[atual]**/**[novo]** referem-se ao estado de 2026-11-21.

---

## 1. Identidade e atmosfera

O Toonix é a **mesa de produção** onde uma página de mangá ou webtoon é limpa, traduzida, letreirada e conferida.
A identidade vem desse ofício, não de tendências de interface: papel, tinta, lápis de rascunho, marcas de corte,
provas de gráfica, retícula e balões.

**Direção artística: Prancheta.** A interface é a mesa; a página é o trabalho sobre ela. A mesa é calma, neutra e
precisa. A página é a única coisa com volume. A cor escolhida pelo usuário é o **lápis** dele: marca onde está a
atenção (ação, seleção, foco, guias), nunca pinta a mesa inteira.

**Filosofia (as cinco regras que decidem dúvidas):**

1. **A arte é a protagonista.** Nada é desenhado por cima da página além do que o usuário está editando. O cromo recua.
2. **O lápis marca, não pinta.** A cor do tema aparece onde algo age ou está selecionado. Superfícies grandes ficam neutras.
3. **Profundidade de papel, não de software.** Degraus de tom e linhas finas separam regiões; só a folha tem sombra.
4. **Cada elemento se explica pelo ofício.** Se um detalhe não vem da produção de quadrinhos nem informa algo, ele sai.
5. **Ferramenta de trabalho longo.** Contraste confortável, texto legível, nada que pisque ou se mexa sem motivo.

**Características-chave:**

- Base neutra papel (claro) / carvão (escuro), igual para as cinco cores; a cor do usuário só marca o que age.
- A folha da página com sombra real de papel; o resto plano.
- Marcas de corte e slug de produção na página ativa (assinatura principal).
- Regiões separadas por linha fina (no editor, três faixas: trilha, página, um painel), em vez de cartões dentro de cartões.
- Trilho vertical de páginas no modo Revisão (a tira do webtoon como linha do tempo).
- Retícula discreta só em estados vazios e no logo; canto de balão só nos avisos.
- Uma ação sólida por tela; o resto em tons leves.

---

## 2. Cores

### 2.1 As cinco cores do tema (valores originais — não alterar)

| Nome | Base [atual] | Texto sobre a base [atual] | Contraste |
|---|---|---|---|
| Roxo (padrão) | `#8b5cf6` | `#0a0514` | 4,75 |
| Azul | `#3b82f6` | `#0c1a31` | 4,73 |
| Verde | `#10b981` | `#0c3125` | 5,59 |
| Laranja | `#f97316` | `#311b0c` | 5,80 |
| Rosa | `#ec4899` | `#310c1e` | 4,95 |

Nomes, valores, a persistência (`localStorage` "toonix-settings".`accentColor`), a aplicação antes da primeira pintura
(`<html data-accent>`) e o favicon dinâmico (`client/modules/accent.js`) ficam como estão.

### 2.2 Papéis da cor (o "lápis")

Toda regra de componente usa **papéis**, nunca o hex. Cada uma das cinco paletas define todos os papéis.

| Papel | Uso | Claro | Escuro |
|---|---|---|---|
| `accent` | preenchimento da ação principal, seleção forte | base | base |
| `accent-on` | texto/ícone sobre `accent` | `-text` [atual] | igual |
| `accent-hover` | hover da ação principal | `-hover` [atual] | igual |
| `accent-pressed` | pressionado | base + sombra interna (ver 6) | igual |
| `accent-line` | traço: anel de foco, contorno de seleção, guias, marcas de corte (≥ 3:1) | `-strong` [atual] | `accent-ink-dark` |
| `accent-ink` | cor como **texto** (links, valores, rótulos ativos) (≥ 4,5:1) | `-muted` [atual] | `accent-ink-dark` |
| `accent-50/100/200` | lavagens: hover de linha, linha selecionada, faixa de seção | [novo] tabela 2.3 | [novo] tabela 2.3 |
| `accent-subtle` | botão secundário (fundo) | `accent` a 14% [novo] | `accent` a 22% [novo] |

Regra: **texto colorido usa `accent-ink`, nunca `accent` nem `accent-line`.** (Corrige os pontos medidos abaixo de 4,5
na auditoria: valor do controle deslizante em Verde/Laranja/Rosa, ferramenta ativa no escuro em Azul/Rosa.)

### 2.3 Escalas derivadas [novo] (calculadas e medidas em 2026-11-21)

Claro: mistura da base com branco. Escuro: mistura da base com a superfície escura tingida.

| Cor | 50 claro | 100 claro | 200 claro | 50 escuro | 100 escuro | 200 escuro | `accent-ink-dark` |
|---|---|---|---|---|---|---|---|
| Roxo | `#f8f5fe` | `#f1ebfe` | `#e5dbfd` | `#24222d` | `#2e273f` | `#392d55` | `#a986f8` [atual] |
| Azul | `#f3f8fe` | `#e7f0fe` | `#d4e4fd` | `#1c252d` | `#1f2e3f` | `#233855` | `#5694f7` [novo] |
| Verde | `#f1fbf7` | `#e2f7f0` | `#caf0e3` | `#182b22` | `#17372a` | `#164735` | `#10b981` [atual] |
| Laranja | `#fff7f1` | `#feeee3` | `#fee0cc` | `#2f2417` | `#412b17` | `#583417` | `#f97316` [atual] |
| Rosa | `#fef4f9` | `#fde9f3` | `#fbd7e9` | `#2e2024` | `#3f232e` | `#54283b` | `#ee5ea5` [novo] |

Medições: `accent-ink` claro sobre `accent-200` ≥ 5,11 (todas); `accent-ink-dark` sobre `accent-100` escuro ≥ 4,55
(todas) e sobre a superfície escura ≥ 5,39; texto escuro do tema (`#e8eae3`) sobre `accent-200` escuro ≥ 8,71.
Azul e Rosa precisam do `accent-ink-dark` novo: com a base, mediam 3,75 e 3,99 sobre o `accent-100` escuro.

### 2.4 Base neutra (a mesa)

**Desde 2026-11-24 os neutros são os mesmos para as cinco cores**: papel no tema claro, carvão no escuro. A cor
do tema fica só nos papéis da seção 2.2. Valores em `client/theme.css`:

| Papel | Claro (papel) | Escuro (carvão) |
|---|---|---|
| `bg` (mesa) | `#ebe8e1` | `#141312` |
| `surface` (painéis e barras) | `#faf9f6` | `#1f1e1c` |
| `border` (linha fina) | `#dcd7ce` | `#34322e` |
| `text` | `#1d1c1a` | `#ece8e1` |
| `text-muted` | `#66625b` (5,1:1 na mesa, 5,7:1 nos painéis) | `#a39e95` |
| `control-off` (borda da caixa vazia) | `#7d786f` (≥ 3:1 na mesa e nos painéis) | — |

Histórico (2026-11-21, revogado em 2026-11-24): os neutros recebiam uma pitada da cor escolhida, conforme a tabela abaixo.

| Papel | Claro (base [atual]) | Tinta | Escuro (base [atual]) | Tinta |
|---|---|---|---|---|
| `bg` (mesa) | `#f6f7f2` | 3% da cor | `#121411` | 4% |
| `surface` (painel) | `#ffffff` | 0% (branco puro: a página e os painéis leem melhor) | `#191b17` | 4% |
| `border` (linha fina) | `#e7e8e1` | 8% | `#2c2f29` | 10% |
| `text` | `#20231e` | 0% | `#e8eae3` | 0% |
| `text-muted` | `#686c63` [novo, substitui `#777b72`] | 0% | `#9a9f93` | 0% |

Exemplos calculados (`bg` claro / `bg` escuro / `surface` escura): Roxo `#f3f2f2` / `#17171a` / `#1e1e20`;
Azul `#f0f3f2` / `#14181a` / `#1a1f20`; Verde `#eff5ef` / `#121b15` / `#19211b`; Laranja `#f6f3eb` / `#1b1811` /
`#221f17`; Rosa `#f6f2ef` / `#1b1616` / `#211d1c`.

O `text-muted` muda porque o atual mede 4,01 sobre a mesa e 4,32 sobre o branco (abaixo de 4,5). `#686c63` mede
≥ 4,81 sobre todas as mesas tingidas e 5,37 sobre o branco. Texto principal: ≥ 14,2 (claro) e ≥ 13,5 (escuro).

### 2.5 Paleta semântica fixa [novo] (independente da cor do tema)

Estados nunca usam a cor do usuário: com o tema Verde, "verde" não pode significar "pronto".

| Papel | Claro (texto/ícone) | Escuro | Contraste mínimo medido | Uso |
|---|---|---|---|---|
| `neutral` | `#5f6459` | `#a7ab9f` | 5,65 | pendente, desligado |
| `info` | `#3d5f7a` | `#8fb4d1` | 6,26 | processando, informação |
| `success` | `#2e7a4a` [atual] | `#6cc28a` [atual] | 4,88 | limpa, traduzida, revisada |
| `warning` | `#8a5a00` | `#e3b341` | 5,51 | precisa de revisão, atenção |
| `danger` | `#b3261e` | `#ff8a78` | 6,07 | falhou, erro |
| `danger-fill` | `#ff745e` [atual] com texto `#2b0f09` [atual] | igual | — | botão de confirmação destrutiva |

Estados do pipeline de página: **pendente** (neutral), **processando** (info), **limpa / traduzida / letreirada**
(success), **precisa revisão** (warning), **falhou** (danger), **revisada** (success + ✓). Sempre **ícone + palavra**;
a cor é reforço, nunca o único sinal.

### 2.6 Onde a cor do tema aparece (e onde não)

| Aparece | Não aparece |
|---|---|
| botão da ação principal (um por tela) | fundo de painéis, barras e páginas inteiras |
| anel de foco, contorno de seleção, aba ativa (sublinhado) | texto corrido |
| ferramenta ativa, página ativa (marcas de corte) | estados (sucesso/erro): usam a paleta 2.5 |
| valores e links (`accent-ink`), caixas marcadas, controles deslizantes | sombras, gradientes, brilhos |
| retícula dos estados vazios e do logo | dentro da área da página (exceto a seleção que o usuário fez) |

---

## 3. Tipografia

### 3.1 Famílias

| Papel | Família | Por quê |
|---|---|---|
| Toda a interface: texto, rótulos, botões, títulos, números, atalhos | **Barlow** (OFL), pesos 400/500/600/700 | grotesca levemente arredondada, nascida de sinalização; legível em tamanhos pequenos; fora do rodízio de fontes "da moda" |
| Letreiramento das páginas | fontes de mangá já empacotadas (`client/fonts/`) | só no conteúdo, **nunca** na interface |

Uma só família desde 2026-11-24: Barlow Semi Condensed (títulos) e IBM Plex Mono (números) saíram do app, e os
arquivos foram apagados. `--font-display` e `--font-mono` continuam existindo como apelidos de
`--font-sans` (módulos e plugins antigos seguem funcionando). Números alinham por **algarismos tabulares**
(`html { font-variant-numeric: tabular-nums }`), não por fonte mono. Barlow está empacotada em `client/fonts/ui/`
(com `OFL-Barlow.txt`), porque o Toonix funciona sem internet.

### 3.2 Escala

| Token | Tamanho / altura de linha | Peso | Uso |
|---|---|---|---|
| `type-meta` | 11 / 1.35 | 500 | metadados, slug, contadores (mínimo absoluto para texto) |
| `type-label` | 12 / 1.35 | 600 | rótulos de controle, botões, abas |
| `type-body` | 13 / 1.5 | 400 | texto da interface, descrições |
| `type-section` | 15 / 1.3 | 600 | títulos de seção e de painel |
| `type-title` | 20 / 1.2 | 600 | título de página (Projetos, Configurações, Loja) |
| `type-display` | 32 / 1.1 | 700 | estados vazios, uma vez por tela no máximo |

Regras: nada abaixo de 11px (hoje há texto de 9px). Contraste de peso, não de cinza: hierarquia por tamanho e peso,
com no máximo três tamanhos por região. Sem caixa-alta na interface (rótulos, títulos, selos, cabeçalhos de
estado, plugin incluído): sempre a grafia normal da frase. Siglas (OCR, IA, ZIP) continuam siglas. Sem espaçamento
largo em texto corrido.

---

## 4. Espaçamento, grade e calha

- Unidade 4px. Escala em tokens: `--space-xs/sm/md/lg` = `4, 8, 16, 24`.
- Espaço por relação: elementos do mesmo grupo a 4–8px; grupos diferentes a 16–24px; regiões a 24px+.
- **Três faixas no editor da Limpeza**: barra superior de 48px; trilha de ferramentas de 56px à esquerda;
  a página; **um** painel à direita (Página atual + Limpeza por IA em cima; pincel, máscara e resultado embaixo); rodapé
  de 28px. Todas as barras têm a mesma altura (48px: barra superior, barra do editor, cabeçalho das páginas do app,
  barra do plugin de Tradução). As regiões encostam e se separam por linha fina de 1px `border`; a calha de 8px anterior
  saiu do editor. Telas de revisão (comparação, Ler capítulo) ficam só com a página.
- Nada de cartão dentro de cartão: uma superfície por região; agrupamento interno por espaço e linha fina.
- Alvos clicáveis: mínimo 24×24px (WCAG 2.2), recomendado 32px de altura em controles de desktop.

---

## 5. Formas, bordas e raios

| Token | Valor | Uso |
|---|---|---|
| `radius-0` | 0 | a página, miniaturas de página, a área de trabalho (a arte nunca é arredondada) |
| `radius-mark` | 2px | selos, etiquetas de status, teclas de atalho |
| `radius-control` | 4px | botões, campos, abas, ferramentas |
| `radius-panel` | 8px | painéis flutuantes, diálogos, menus, cartões de projeto |
| `radius-balloon` | 8px com um canto 0 | avisos e dicas (ver 8.5) |
| `radius-round` | 50% | só bolinhas: amostras de cor, pontos de status |

Nomes no código (`client/theme.css`): `--radius-xs` 4px, `--radius-sm` 6px (dicas, menus do plugin), `--radius-md`
8px, `--radius-lg` 10px. Sem pílulas em botões. Raios aninhados: raio interno = raio externo − espaço entre eles (ou 0).
Borda e raio no mesmo elemento. Bordas: 1px `border` (linha fina); 2px `accent-line` só para seleção e foco.

---

## 6. Profundidade e sombras

| Nível | Tratamento | Uso |
|---|---|---|
| 0 — mesa | `bg`, sem borda | fundo do app, calhas |
| 1 — painel | `surface` + linha fina 1px | barras laterais, listas, formulários |
| 2 — flutuante | `surface` + linha fina + sombra única: claro `0 8px 24px rgba(20,22,18,.12)`, escuro `0 8px 24px rgba(0,0,0,.45)` | menus, diálogos, paleta flutuante, avisos |
| folha | sombra de papel em duas camadas: contato `0 1px 1px rgba(20,22,18,.20)` + ambiente `0 6px 18px rgba(20,22,18,.10)`; escuro: `rgba(0,0,0,.6)` / `rgba(0,0,0,.35)` | **só** a página no editor e na Revisão |

- Hover em botões e linhas: mudança de fundo (`accent-50` ou um degrau de neutro), nunca crescer ou levantar.
- Pressionado: mesma cor + sombra interna `inset 0 2px 0 rgba(0,0,0,.18)` (o botão "afunda" no papel). Não escurecer o
  preenchimento: medido, escurecer 16% derruba o texto para 3,5–4,2:1.
- Sem brilhos coloridos, sem sombra tingida pela cor do tema, sem "vidro" decorativo.

**Gradientes:** nenhum gradiente decorativo. A retícula (seção 8.4) é um padrão de pontos, não um gradiente.
Única exceção permitida: um véu de rolagem (fade de 16px na borda de listas roláveis), em neutros.

---

## 7. Componentes e estados

Estados de todo componente interativo: repouso, hover, pressionado, foco (teclado), desabilitado, e quando couber
selecionado/ativo. Desabilitado = 45% de opacidade + cursor padrão; nunca só a cor.

**Foco (todos):** contorno sólido 2px `accent-line` com 2px de afastamento. Medido: ≥ 3,92 (claro) e ≥ 4,53 (escuro).
O anel atual (cor a 42% de opacidade) mede 1,5–2,2:1 e deixa de ser usado.

### 7.1 Botões

| Tipo | Repouso | Hover | Regra |
|---|---|---|---|
| Principal | `accent` + `accent-on`, 4px | `accent-hover` | **um por tela** (a ação que avança o trabalho: Processar capítulo, Exportar, Traduzir) |
| Secundário | `accent-subtle` + `accent-ink` | `accent-100` | ações de apoio da mesma tarefa |
| Neutro | transparente + linha fina + `text` | degrau de neutro | demais ações (Renomear, Duplicar, Versões) |
| Destrutivo | neutro com texto `danger`, separado das demais ações por espaço | fundo `danger` a 8% | Excluir; a confirmação é o diálogo de confirmação (`danger-fill`) |
| Ícone | 32×32, ícone na cor do texto, sem caixa colorida | degrau de neutro | sempre com nome acessível e dica com o atalho |

Rótulos de botão: verbo + objeto ("Processar capítulo"); sem setas "→/←" no texto (direção é ícone).

### 7.2 Ferramentas (trilha)

**Editor de página:** trilha vertical de 56px à esquerda com os seis botões de sempre (Mão, Pincel, Borracha,
Reparar, Reconstrução por IA, Conta-gotas), só ícone, 40×40px. O nome continua no botão para leitores de tela; nome e
tecla aparecem na dica (7.7). Ativa: fundo `accent-100`, ícone `accent-ink` e barra de 2px `accent-line` à esquerda.
Em telas ≤ 850px a trilha vira uma faixa com nomes (grade de 3); no Lado a lado ela continua vertical.
**Ferramentas do capítulo:** paleta flutuante (nível 2, movível, com cadeado), em lista: nome + tecla.

### 7.3 Abas e modos

Abas (Limpeza / Plugins / Lado a lado; categorias das Configurações): texto `type-label`; ativa com sublinhado 2px
`accent-line` e texto `text`; inativas `text-muted`. Sem fundo preenchido na aba ativa.

### 7.4 Campos, caixas de seleção, controles deslizantes

- Campo: `surface`, linha fina, 4px; foco = contorno de foco; erro = linha `danger` + mensagem que diz como corrigir.
- **Opção liga/desliga = caixa de seleção**, no lugar do interruptor redondo: caixa de 16px num alvo de
  24px, borda `control-off` (≥ 3:1), marcada = preenchida com `accent` e marca em `accent-on` (≥ 4,5:1). Mesmos
  elementos e o mesmo estado (`role="switch"`/`aria-checked` ou `input type=checkbox`); só a aparência mudou. Rótulo à
  esquerda, sempre visível.
- Controle deslizante: trilho neutro, parte preenchida e polegar `accent-line`; valor em `accent-ink`, algarismos tabulares.

### 7.5 Selos de status

Ponto 6px + palavra, `type-meta`, cor da paleta semântica (2.5), fundo transparente ou a cor a 10%. Selo de versão e
"oficial" da Loja: `radius-mark`, contorno 1px; nunca em inglês na interface em português.

### 7.6 Diálogos

Só aparência: `radius-panel`, nível 2, título `type-section`, texto `type-body`, botões à direita (neutro primeiro,
depois a ação). Perguntas destrutivas continuam começando em Cancelar e usando `danger-fill`. A lógica de
`client/modules/dialog.js` não muda.

### 7.7 Avisos (toasts) e dicas

Avisos: forma de balão (`radius-balloon`); o canto reto aponta para a origem (avisos no canto inferior direito: canto
inferior direito reto). Ícone de estado + frase que diz o que aconteceu e o que fazer. Sem cauda desenhada. (Hoje os
avisos ainda são escuros nos dois temas: pendência registrada.)

**Dicas de botão** (`client/modules/tooltips.js`): uma única dica para todo botão do app e dos plugins. Visual:
nível 2 (`surface`, linha fina, sombra flutuante), `--radius-sm`, nome em negrito + tecla num quadradinho com linha
fina + descrição em `text-muted`. Abre em ~500ms com o mouse, na hora entre botões vizinhos e no foco por teclado;
nunca no toque. Na trilha abre ao lado, para não cobrir a ferramenta seguinte. Texto vem do registro de ferramentas
(`client/modules/tool-registry.js`) ou do `title`/`aria-label` do botão, sempre como texto. Esc, clique, rolagem ou sair do botão a fecham; o
Esc segue para o editor.

---

## 8. Elementos exclusivos (mangá e webtoon)

### 8.1 A folha

A página no editor é uma folha: `radius-0`, sombra de papel (seção 6), sobre a mesa. Margem mínima de 24px até a
borda da área da página. Nenhum controle flutua por cima da folha, exceto a seleção/máscara que o usuário está editando.

### 8.2 Marcas de corte (assinatura principal)

Quatro cantos em L, 12px de braço, 1px `accent-line`, afastados 6px da folha — marcam a **página ativa** no editor, a
página atual na Revisão e a miniatura selecionada na galeria. É a forma de "seleção" do Toonix: aparece em qualquer
tela onde uma página está escolhida. Nunca decorativa (sem página escolhida, sem marcas).

### 8.3 Slug de produção

Linha de metadados abaixo da folha, como o slug das provas de gráfica: `type-meta` com algarismos tabulares,
`text-muted`, sem caixa-alta. Ex.: `Pág. 03/32   800 × 1600   limpa   revisada`. Separadores por espaço fixo,
não por "·". É informação real (posição, tamanho, estado), por isso existe.

### 8.4 Retícula

Padrão de pontos (screentone) em 45°, ponto 1px a cada 6px, cor `accent` a 18% (claro) / 22% (escuro).
**Permitido só em:** estados vazios (área atrás da ilustração e da frase) e no logo. **Proibido:** atrás de texto
pequeno, em painéis de trabalho, dentro ou perto da folha.

### 8.5 Canto de balão

Ver 7.7. Só em avisos e dicas — não em botões, cartões ou diálogos.

### 8.6 Trilho de páginas (modo Revisão)

Coluna vertical à esquerda com a tira do capítulo: miniaturas `radius-0` em proporção natural, ligadas por uma linha
fina vertical (a "espinha" da tira); número da página (algarismos tabulares) à esquerda de cada uma; ponto de status (2.5) ao lado.
Página atual: marcas de corte + número em `accent-ink`. Funciona como a rolagem natural de um webtoon.

### 8.7 Galeria de projetos e capítulos

Cada projeto é uma folha: capa `radius-0` em proporção natural (tira longa ou página de mangá), título
`type-section`, slug com páginas e data. Projeto aberto: marcas de corte na capa (substitui o selo "OPEN").
Ações: "Abrir" principal; demais neutras; "Excluir" separado.

### 8.8 Logo

O "T." continua. Fundo `accent` com retícula fina na metade inferior (como uma capa impressa), texto `accent-on`.
O favicon dinâmico mantém o desenho atual e a cor da paleta (`accent.js`); a retícula não entra no favicon (16px).

---

## 9. Temas claro e escuro

- **Claro (papel):** mesa `#ebe8e1`, painéis `#faf9f6`, folha com sombra suave, texto `#1d1c1a` (G: igual nas 5 cores).
- **Escuro (carvão):** mesa `#141312` (nunca `#000`: o preto da tinta do mangá precisa se distinguir da interface),
  painéis `#1f1e1c`, folha com sombra mais forte, texto `#ece8e1`.
- A **barra superior** acompanha o tema (hoje ela é escura nos dois): no claro vira um painel nível 1.
- Ordem de luminância no escuro: mesa < painel < flutuante; a folha é sempre a coisa mais clara da tela (é a arte).
- A cor do tema não muda de valor entre temas; mudam os papéis (`accent-ink-dark`, escalas escuras, `accent-subtle` 22%).

---

## 10. Movimento

- Só o que muda de estado se move: cor, opacidade, posição de painéis que abrem. Nada de `transition: all`.
- 140ms `ease-out` para cor/opacidade; 200ms para painéis que deslizam. Sem molas, sem crescer no hover.
- `prefers-reduced-motion`: transições de posição viram corte seco.
- Indicador de progresso: barra contínua em `accent-line`; sem pulsar.

---

## 11. Acessibilidade (obrigatório)

| Regra | Valor |
|---|---|
| Texto normal | ≥ 4,5:1 (WCAG 1.4.3) |
| Texto grande (≥ 24px, ou ≥ 18,66px em negrito) | ≥ 3:1 |
| Ícones, bordas de controle, marcas de corte, foco | ≥ 3:1 (1.4.11) |
| Foco visível | contorno 2px `accent-line`, afastamento 2px, em todo elemento focável |
| Tamanho mínimo de texto | 11px |
| Alvo clicável | ≥ 24×24px; 32px recomendado |
| Cor nunca sozinha | estado = ícone + palavra; seleção = marcas de corte + contorno |
| Movimento | respeitar `prefers-reduced-motion` |
| Idioma | interface em português inteira em português (sem "OFFICIAL", "Edited", "installed") |

Toda combinação nova precisa passar em `tests/test_theme_contrast.mjs` (escalas, base neutra única, borda da caixa de
seleção e paleta semântica, nos 5 temas × claro/escuro) e numa medição no navegador real.

---

## 12. Exemplos de aplicação

**Barra superior (claro)**

```
┌──────────────────────────────────────────────────────────────────────────────────────┐
│ [T.] TOONIX   Projeto: Solo Hunter — cap. 12     Limpeza  Plugins  Lado a lado    ⌂ ☰ ◐ ⚙  [Exportar] │
│                                                  ‾‾‾‾‾‾‾ (sublinhado accent-line)                    │
└──────────────────────────────────────────────────────────────────────────────────────┘
```
Um só botão sólido (Exportar). Estado do servidor vira ponto + palavra no rodapé, não na barra.

**Editor (três faixas)**

```
┌ barra superior 48px ─────────────────────────────────────────────────────────────────────┐
├──────┬ barra do editor 48px ─────────────────────────────┬ painel ────────────────────────┤
│  ✋  │      ⌐                              ¬             │ Página atual                   │
│▌ ✎  │        ┌────────────────────────┐                  │ Limpeza por IA                 │
│  ⌫  │        │                        │ ← folha, sombra  │  ☑ Encontrar texto             │
│  ↺  │        │         página         │                  │  ☑ Onomatopeias                │
│  ✦  │        └────────────────────────┘                  │ [Limpar esta página] (fixo)    │
│  ⌖  │      ∟                              ⌙             ├────────────────────────────────┤
│ 56px │                                                    │ Ferramentas · pincel · máscara │
│      ├ rodapé 28px ───────────────────────────────────────┤ Resultado da limpeza           │
└──────┴────────────────────────────────────────────────────┴────────────────────────────────┘
```

**Revisão com trilho**

```
┌ trilho ┐ ┌──────────── folha atual ────────────┐ ┌ ações ─────────────┐
│ 01 ▯ ● │ │                                      │ │ Anterior  Próxima  │
│ 02 ▯ ● │ │   ⌐                            ¬     │ │ [Reparar página]   │
│⌐03 ▯ ●¬│ │          página 03                   │ │ Mostrar original   │
│ 04 ▯ ○ │ │   ∟                            ⌙     │ │ Excluir página     │
│ 05 ▯ ○ │ └──────────────────────────────────────┘ └────────────────────┘
```

**Estado vazio:** retícula no fundo da área, ilustração da tira, frase `type-display` curta ("Solte uma página para
começar"), um botão principal. **Aviso:** balão com canto inferior direito reto, "Projeto criado. Ele é salvo
automaticamente." **Galeria:** folhas em proporção natural; a aberta com marcas de corte; "Excluir" afastado.

---

## 13. Fazer e não fazer

**Fazer**
- Usar papéis (`accent-ink`, `accent-line`…), nunca o hex de uma das cinco cores no componente.
- Uma ação principal sólida por tela.
- Marcar seleção de página com marcas de corte; foco com contorno 2px.
- Separar regiões por linhas finas de 1px; deixar só a folha com sombra.
- Mostrar estado com ícone + palavra e a paleta fixa.

**Não fazer**
- Pintar painéis, barras ou fundos com a cor do tema; usar a cor do tema para "sucesso".
- Gradientes, brilhos, vidro, sombra tingida, crescer no hover.
- Pílulas em botões; cantos arredondados na arte; cartões dentro de cartões.
- Rótulos em caixa-alta sobre todo título; texto ligado por "·"; setas dentro do texto do botão.
- Texto abaixo de 11px; cinza claro sobre papel; texto em inglês na interface em português.
- Retícula fora dos estados vazios e do logo; balão fora dos avisos.
- Copiar a identidade de outro produto (os sistemas de referência são estudo, não modelo).

---

## 14. Responsivo

| Largura | Comportamento |
|---|---|
| ≥ 851px | três faixas: trilha 56px, página, um painel à direita (largura ajustável no menu Layout) |
| ≤ 850px | uma coluna: página, trilha como faixa com nomes, painéis embaixo; no Lado a lado a trilha segue vertical |
| < 600px (celular, acesso pela rede) | uma coluna; folha em largura total; alvos ≥ 44px |

Barra superior: nunca rola nem corta; rótulos secundários viram só ícone conforme a largura (consultas de
contêiner, contando o tamanho da interface). Como último recurso, quebra em uma segunda linha.
