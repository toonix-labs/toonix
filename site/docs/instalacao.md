---
title: "Instalação"
permalink: /docs/instalacao/
excerpt: "Instalar, atualizar e remover o Toonix no Windows e no Linux."
---
Baixe o pacote do seu sistema na [página de download]({{ '/download/' | relative_url }}). Todos os pacotes vêm do
repositório oficial [toonix-labs/toonix-releases](https://github.com/toonix-labs/toonix-releases/releases).

## Windows

Requisitos: Windows 10 ou 11, 64 bits.

1. Abra o `Toonix-Setup-<versão>.exe`.
2. O instalador ainda não é assinado digitalmente. Se o Windows mostrar o aviso do SmartScreen, confira a soma
   SHA-256 do arquivo (veja [Download]({{ '/download/' | relative_url }})) e escolha **Mais informações → Executar
   assim mesmo**.
3. Siga o assistente, em português do Brasil ou inglês. A instalação é por usuário e não pede administrador.
   A opção "para todos os usuários" pede administrador.
4. O instalador cria o atalho no Menu Iniciar e oferece um atalho na área de trabalho.
5. Se o WebView2 da Microsoft não estiver instalado, o instalador baixa e instala.
6. Os modelos de IA (cerca de 220 MB) são baixados numa página com progresso. Cada arquivo é conferido pela soma
   SHA-256. Se a rede falhar, o Toonix é instalado mesmo assim e avisa como baixar os modelos depois.
7. No fim, escolha **Abrir o Toonix**.

O programa fica em `%LOCALAPPDATA%\Programs\Toonix`.

## Linux

Requisitos: x86_64 com glibc 2.35 ou mais nova (Ubuntu 22.04+, Debian 12+, Linux Mint 21+, Pop!_OS 22.04+).

### AppImage

```bash
chmod +x Toonix-<versão>-x86_64.AppImage
./Toonix-<versão>-x86_64.AppImage
```

O AppImage não instala nada no sistema. Sem FUSE, rode com
`APPIMAGE_EXTRACT_AND_RUN=1 ./Toonix-<versão>-x86_64.AppImage`.

### Pacote .deb

```bash
sudo apt install ./toonix_<versão>_amd64.deb
```

Depois, abra **Toonix** no menu de aplicativos ou rode `toonix` no terminal.

### Janela e navegador

A janela própria usa o WebKitGTK do sistema (`libwebkit2gtk-4.1-0` e `gir1.2-webkit2-4.1`; o `.deb` recomenda
esses pacotes, e o `apt` os instala por padrão). Sem ele, o Toonix abre a mesma interface no navegador. Para abrir no navegador de propósito, use
a opção `--browser`.

### Modelos de IA

Para baixar ou conferir os modelos sem abrir a interface, use a opção `--setup-models`.

## Onde ficam os seus dados

| Sistema | Pasta |
|---|---|
| Windows | `%LOCALAPPDATA%\Toonix` |
| Linux | `~/.local/share/toonix` (ou `$XDG_DATA_HOME/toonix`) |

Ficam nessa pasta os projetos, os modelos, as configurações, os backups e os registros (`logs`). As chaves de API
dos provedores de tradução ficam no cofre do sistema (Gerenciador de Credenciais do Windows ou chaveiro do Linux)
quando ele existe.
Instalar, atualizar ou remover o programa não apaga essa pasta.

## Atualizar

Em **Configurações → Atualizações · celular → Atualizações**, aperte **Verificar agora**. O Toonix só procura versões novas quando você
pede. Cada versão vem com um manifesto assinado, e o Toonix confere a assinatura e a soma SHA-256 do arquivo
antes de instalar.

| Pacote | O que o Toonix faz | O que você faz |
|---|---|---|
| Windows | baixa, confere, instala em silêncio, fecha e reabre na versão nova | confirma **Instalar** |
| AppImage | baixa, confere, troca o arquivo (guarda o anterior) e reabre | confirma **Instalar** |
| `.deb` | baixa e confere; não instala, porque o `apt` exige administrador | roda o comando `sudo apt install` mostrado |

Os seus dados não são tocados na atualização. Instalações anteriores à 0.1.1 não recebem atualização automática:
instale a versão atual à mão.

## Desinstalar

- **Windows:** Configurações do Windows → Aplicativos → Toonix → Desinstalar. No fim, o desinstalador pergunta se
  deve apagar também os seus dados; o padrão é **Não**.
- **AppImage:** apague o arquivo.
- **.deb:** `sudo apt remove toonix`. A pasta de dados do usuário continua no lugar.

## Rodar pelo código-fonte

O [repositório do código-fonte](https://github.com/toonix-labs/toonix) tem scripts que preparam tudo:
`start_windows.bat` no Windows e `sh start_linux.sh` no Linux, com Python 3.10 a 3.13. Nesse modo, se houver uma
GPU NVIDIA, os scripts instalam a aceleração CUDA e voltam para a CPU se a GPU não puder ser usada. O README do
repositório tem os detalhes.
