---
title: "Novidades"
classes: wide
permalink: /changelog/
excerpt: "Mudanças de cada versão publicada do Toonix."
---
Esta página lista as versões publicadas no repositório oficial
[toonix-labs/toonix-releases](https://github.com/toonix-labs/toonix-releases/releases). As notas completas de
cada versão ficam na página da release.

## 0.1.3 — 28/11/2026

[Release v0.1.3](https://github.com/toonix-labs/toonix-releases/releases/tag/v0.1.3) · versão estável atual

- Atualizações diferenciais (Windows): a partir desta versão, uma correção pequena baixa só os arquivos que mudaram,
  não o instalador inteiro. Se algo der errado na troca, a versão anterior volta sozinha.
- Conexão com o servidor mais confiável: abrir o Toonix duas vezes seguidas não deixa mais uma janela em
  "Failed to fetch"; a tela mostra Conectando / Reconectando e se reconecta sozinha.
- Quem tem a 0.1.2 recebe esta versão pelo próprio Toonix, como pacote completo (**Configurações → Atualizações →
  Verificar agora**).

[Baixar a versão 0.1.3]({{ '/download/' | relative_url }}){: .btn .btn--primary}

## 0.1.2 — 28/11/2026

[Release v0.1.2](https://github.com/toonix-labs/toonix-releases/releases/tag/v0.1.2)

- Visual novo e mais limpo em todo o app: fundo neutro (papel no tema claro, carvão no escuro) com as 5 cores de
  destaque, uma só fonte, barras e painéis mais enxutos.
- Dicas ao passar o mouse (ou focar pelo teclado) em todos os botões.
- Configurações → Dicionário de ferramentas: todas as ferramentas e atalhos, com busca.
- Páginas cheias (Configurações, Loja, Tarefas, Projetos) com textos maiores; o tamanho da interface vale também
  para elas.
- Plugin de Tradução 1.19.9: botões de tradução reunidos no menu "Traduzir".
- Quem tem a 0.1.1 recebe esta versão pelo próprio Toonix (**Configurações → Atualizações · celular → Atualizações → Verificar agora**).

[Baixar a versão 0.1.2]({{ '/download/' | relative_url }}){: .btn .btn--primary}

## 0.1.1 — 21/11/2026

[Release v0.1.1](https://github.com/toonix-labs/toonix-releases/releases/tag/v0.1.1)

Primeira versão distribuível com atualização automática assinada.

- Pacotes: instalador para Windows (`Toonix-Setup-0.1.1.exe`), AppImage (`Toonix-0.1.1-x86_64.AppImage`) e
  `.deb` (`toonix_0.1.1_amd64.deb`).
- Atualizações pelo próprio Toonix, com manifesto assinado e soma SHA-256 conferidos antes de instalar. No
  Windows e no AppImage, o Toonix instala e reabre sozinho; no `.deb`, mostra o comando `apt`.
- Instalações anteriores à 0.1.1 não recebem a atualização automática: instale esta versão à mão.

