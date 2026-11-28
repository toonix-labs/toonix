---
title: "Download"
classes: wide
permalink: /download/
excerpt: "Baixe o Toonix para Windows ou Linux."
---
{% assign rel = site.data.release %}
Versão estável **{{ rel.version }}**, publicada em {{ rel.date | date: "%d/%m/%Y" }}: {{ rel.notes }}

{% include download-cards.html hashes=true %}

Os arquivos ficam no repositório oficial de versões,
[toonix-labs/toonix-releases]({{ rel.release_url }}). Lá também estão
[todas as versões publicadas]({{ rel.all_releases_url }}).

## Requisitos

| Sistema | Pacote | Requisitos |
|---|---|---|
| Windows | `Toonix-Setup-{{ rel.version }}.exe` | Windows 10 ou 11, 64 bits. Não precisa de administrador. Espaço para o programa e cerca de 220 MB de modelos de IA. |
| Linux | AppImage | x86_64 com glibc 2.35 ou mais nova (Ubuntu 22.04+, Debian 12+, Linux Mint 21+, Pop!_OS 22.04+). |
| Linux | `.deb` | Ubuntu, Debian e derivados (amd64). O `apt` instala as dependências. |
{: .tx-table}

Os pacotes usam o processador (CPU). A aceleração por GPU NVIDIA (CUDA) está disponível ao rodar o Toonix pelo
código-fonte, com os scripts de instalação.

No Linux, a janela própria do Toonix usa o WebKitGTK do sistema (`libwebkit2gtk-4.1-0` e `gir1.2-webkit2-4.1`). Sem
ele, o Toonix abre a mesma interface no navegador.

## Instalar

**Windows:** abra o `Toonix-Setup-{{ rel.version }}.exe` e siga o assistente. O instalador baixa os modelos de IA
e confere cada arquivo. O instalador ainda não é assinado digitalmente: o Windows pode mostrar o aviso do
SmartScreen. Confira a soma SHA-256 acima e escolha **Mais informações → Executar assim mesmo**.

**Linux, AppImage:**

```bash
chmod +x Toonix-{{ rel.version }}-x86_64.AppImage
./Toonix-{{ rel.version }}-x86_64.AppImage
```

Sem FUSE no sistema: `APPIMAGE_EXTRACT_AND_RUN=1 ./Toonix-{{ rel.version }}-x86_64.AppImage`.

**Linux, .deb:**

```bash
sudo apt install ./toonix_{{ rel.version }}_amd64.deb
```

Depois, abra **Toonix** no menu ou rode `toonix` no terminal.

Passo a passo completo: [Instalação]({{ '/docs/instalacao/' | relative_url }}).

## Conferir o arquivo baixado

Compare a soma do arquivo com a soma SHA-256 mostrada acima:

```powershell
# Windows (PowerShell)
Get-FileHash .\Toonix-Setup-{{ rel.version }}.exe -Algorithm SHA256
```

```bash
# Linux
sha256sum Toonix-{{ rel.version }}-x86_64.AppImage toonix_{{ rel.version }}_amd64.deb
```

## Atualizações

A partir da versão 0.1.1, o Toonix procura versões novas quando você pede, em **Configurações → Atualizações · celular → Atualizações → Verificar agora**. Cada
versão vem com um manifesto assinado. O Toonix confere a assinatura e a soma do arquivo antes de instalar. No
Windows e no AppImage, ele instala e reabre sozinho. No `.deb`, ele baixa o pacote e mostra o comando `apt` para
você rodar.

## macOS e código-fonte

Não há pacote para macOS. O código-fonte está em
[github.com/toonix-labs/toonix](https://github.com/toonix-labs/toonix). O README de lá explica como rodar o
Toonix com os scripts de instalação (`start_windows.bat` ou `start_linux.sh`), com Python 3.10 a 3.13.
