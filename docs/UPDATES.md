# Atualizações assinadas (M12a, M12b1, M12b2, M12b3a, M12b3b, M12b3c)

Formato, verificação, consulta, download e tela prontos (`toonix/update.py`, `toonix/api/updates.py`,
`client/modules/update-settings.js`) e a rota de instalação com todas as checagens (M12b3a). Instalação real no
Windows (M12b3b) e Linux (M12b3c: AppImage troca sozinho; `.deb` só mostra o comando `apt`), abaixo.

## Estado publicado (2026-11-28)

- Versão 0.1.3 publicada em `toonix-labs/toonix-releases`: release `v0.1.3` (latest) com os 3 pacotes e o patch
  `Toonix-patch-0.1.2-to-0.1.3-windows-x64.zip`; release fixa `channels` com `latest-stable.json` + `.sig`. Canais
  `beta`/`development` sem manifesto (404, pulados).
- Testes reais antes de produção: 0.1.0 → 0.1.1 nas 3 plataformas; 0.1.1 → 0.1.2 e 0.1.2 → 0.1.3 com o AppImage real
  (troca + `.previous` + reabriu); Windows 0.1.2 real recebeu a 0.1.3 completa e o download foi verificado.
- Atualizações diferenciais (abaixo) existem a partir da 0.1.3: a 0.1.2 e anteriores sempre recebem o pacote completo
  (ignoram o campo `patches`). O primeiro patch aplicável em produção será 0.1.3 → 0.1.4.

| Plataforma | O que o Toonix faz | O que o usuário faz |
|---|---|---|
| Windows (`windows-x64`) | verifica, baixa, confere SHA-256, roda o instalador em silêncio (instalação por usuário), fecha e reabre na versão nova | só confirma "Instalar" |
| AppImage (`linux-x64-appimage`) | verifica, baixa, confere, troca o arquivo de forma atômica (guarda `.previous`) e reabre | só confirma "Instalar" |
| `.deb` (`linux-x64-deb`) | verifica, baixa e confere; NÃO instala (apt exige root) e mostra `sudo apt install <arquivo verificado>` | roda o comando no terminal |

Instalações antigas: cópias anteriores à 0.1.1 não têm a chave pública real ou consultam uma origem antiga. Elas
nunca recebem atualização automática: instalar a 0.1.1 à mão (baixar de `v0.1.1`). A partir da 0.1.1, as próximas versões chegam pelo atualizador.

## Manifesto

Por canal (`stable`, `beta`, `development`): `latest-<canal>.json` + `latest-<canal>.json.sig`
(base64 da assinatura Ed25519 dos bytes exatos do JSON).

```json
{
  "channel": "stable", "version": "0.2.0", "date": "2026-11-14", "notes": "...",
  "platforms": {
    "windows-x64":        {"url": "https://...", "size": 123, "sha256": "<64 hex>"},
    "linux-x64-appimage": {"url": "https://...", "size": 123, "sha256": "<64 hex>"},
    "linux-x64-deb":      {"url": "https://...", "size": 123, "sha256": "<64 hex>"}
  }
}
```

Regras (falhou → bloqueia): assinatura conferida antes de ler o JSON; URL só `https://`; arquivo baixado conferido
por tamanho e SHA-256 antes de instalar. Usuário `stable` só recebe `stable`; `beta` recebe `stable`+`beta`;
`development` recebe todos. Sem chave pública embutida, todo manifesto é rejeitado.

## Chave de assinatura

Chave pública Ed25519 embutida em `PUBLIC_KEY_HEX` (`toonix/update.py`):
`3ebd8a4a211bb79de0673eac78ddfb46e61b901d568f0a030b9c5f0f2283b2fc`.
Origem padrão: `https://github.com/toonix-labs/toonix-releases/releases/download/channels/`.
O código-fonte fica em `toonix-labs/toonix`; o repositório `toonix-labs/toonix-releases` só guarda releases. A
release de tag fixa `channels` (publicada, não rascunho, NÃO marcada como latest) guarda os 6 manifestos:
`latest-{stable,beta,development}.json` + `.sig`. Instaladores em releases por versão (`vX.Y.Z`); a `url` absoluta
do manifesto aponta para eles. Assinatura e publicação são manuais e locais: nenhum workflow assina e não há Secret
de assinatura no GitHub. Ver "Publicar (manual)" abaixo.

A chave privada fica fora do repositório, com acesso restrito a quem publica as versões. Nenhum comando abaixo
mostra a chave. Recursos do `packaging/sign_manifest.py` para guardá-la:
1. Proteger uma chave em texto: `python packaging/sign_manifest.py --protect <arquivo>.key` pede uma frase-senha
   2 vezes (mín. 12 caracteres), grava `update-private.pem` (PKCS#8 com scrypt + AES-256), confere que abre na mesma
   chave e imprime a pública, que deve ser a embutida. `--delete-plain` apaga o arquivo em texto depois; sem ele,
   o texto continua no lugar.
2. Cópias de segurança: guarde o `.pem` em mais de um lugar seguro e a frase-senha separada dele (por exemplo, num
   gerenciador de senhas). Testar uma cópia: `python packaging/sign_manifest.py qualquer.json --key-file <cópia>.pem`
   (gera `qualquer.json.sig`).
3. Assinar localmente: `--key-file update-private.pem` (frase pedida ou `TOONIX_UPDATE_KEY_PASSPHRASE`).

Gerar uma chave nova (só se a atual for perdida; exige release manual com a nova pública):
`python packaging/sign_manifest.py --genkey <pasta fora do repositório>` e colar a pública em `PUBLIC_KEY_HEX`.

Nunca commitar a chave privada. Perder a chave privada = apps antigos não aceitam novas versões (troca exige
release manual com a nova chave pública).

## Assinar

Padrão: `--key-file update-private.pem` (ver "Publicar"). O modo por variável `TOONIX_UPDATE_KEY=<hex>` continua no
script, mas não é usado (não há assinatura em CI).

Testes: `tests/test_update.py` (chaves de teste geradas em pasta temporária).

## Publicar (manual)

1. Instaladores: `gh release create vX.Y.Z Toonix-Setup-X.Y.Z.exe Toonix-X.Y.Z-x86_64.AppImage toonix_X.Y.Z_amd64.deb
   --repo toonix-labs/toonix-releases` (beta pode ser `--prerelease`; o `.exe` é cópia renomeada do
   `dist/Toonix-Setup.exe`). Colar no manifesto a `url` absoluta de cada asset, o tamanho e o SHA-256.
   Recomendado: testar antes numa release temporária (`channels-test`) com `TOONIX_UPDATE_URL`.
2. Assinar localmente: `.venv313\Scripts\python.exe packaging\sign_manifest.py latest-<canal>.json --key-file
   update-private.pem` → `latest-<canal>.json.sig`.
3. Subir o PAR no MESMO comando (o app bloqueia a busca se o `.json` estiver sem `.sig` ou com o `.sig` antigo):
   `gh release upload channels latest-<canal>.json latest-<canal>.json.sig --clobber --repo toonix-labs/toonix-releases`
4. Conferir: `curl -sL https://github.com/toonix-labs/toonix-releases/releases/download/channels/latest-<canal>.json`
   (e o `.sig`) devolvem os arquivos novos; depois "Verificar agora" no app.

Canal sem `.json` publicado é pulado (não bloqueia os outros).

## Consulta e download (M12b1)

- Origem: `TOONIX_UPDATE_URL` = pasta `https://` com os manifestos (padrão: release `channels` de `toonix-labs/toonix-releases`). Vazio = desligado.
- Canal: configuração `update_channel` (`stable` padrão, `beta`, `development`) em `POST /api/settings`.
- `GET /api/update` estado · `POST /api/update/check` consulta os canais aceitos e guarda a oferta verificada ·
  `POST /api/update/download` baixa SÓ a oferta verificada pelo servidor (o cliente não manda URL nem hash).
- Download em `<dados>/updates/<arquivo>.part`, retoma com `Range` (confere `Content-Range`); servidor que ignora
  `Range` → recomeça. Corte de conexão mantém o `.part`. Bytes a mais, SHA-256 ou tamanho errado → `.part` apagado.
  Só vira o nome final depois de verificado. Manifesto > 256 KB, sem `.sig` ou no canal errado → bloqueado.
- Plataforma: `windows-x64`; `linux-x64-appimage` (variável `APPIMAGE`); `linux-x64-deb`. Rodando do código-fonte
  não há atualização (`supported: false`).

- Origem: as rotas POST seguem o middleware global de `toonix/api/app.py` (Origin de outro site ou `null` → 403
  `forbidden_origin`; sem Origin = ferramenta local, aceito). DNS rebinding: Host que não seja IP,
  `localhost` ou `TOONIX_HOST` → 403 `forbidden_host` (todas as rotas, todos os métodos).
- `/api/tasks`: o download aparece como `update_download` (`running`/`done`/`failed`, progresso real). Sem
  cancelamento (o sistema de tarefas não tem cancelamento genérico); um só download por vez.
- Canal trocado depois da consulta: o download da oferta antiga é recusado (409) se o canal novo não aceita o
  canal dela (beta nunca chega a quem voltou para stable). A tela consulta de novo sozinha ao trocar o canal.
- Tela (M12b2): Configurações → Atualizações: versão instalada, canal, "Verificar agora", novidades, "Baixar" com
  barra de progresso (consulta `GET /api/update` a cada 1 s só enquanto verifica/baixa). Avisos: não configurado
  (`configured: false`) e código-fonte (`supported: false`). Verificação automática ao abrir: não existe (adiada).
- Instalar (M12b3a): `POST /api/update/install` com `{"version": "<versão pronta>", "confirm": true}` (sem isso → 422;
  versão diferente da pronta → 409). Só no estado `ready`; uma instalação por vez (`installing`; verificar, baixar
  e instalar de novo → 409). Logo antes de rodar, `update.installable` confere de novo: canal atual aceita o canal
  da oferta (beta não instala em quem voltou para stable), versão mais nova que a instalada, arquivo final dentro de
  `<dados>/updates` (nunca `.part`, link ou outro caminho), tamanho e SHA-256. Arquivo adulterado → apagado;
  recusa → `failed` (verificar e baixar de novo). Instalador que não inicia → volta a `ready` com o erro; o Toonix
  segue funcionando. O cliente só confirma: oferta, arquivo e canal são do próprio servidor.

Testes: `tests/test_update_service.py` (servidor HTTP local; só os testes liberam `http://`).

## Instalação real no Windows (M12b3b)

Botão "Instalar" (Configurações → Atualizações, estado `ready`) com `confirm()`; o servidor decide tudo (acima).
`update.launch_windows`, depois de `update.installable`:
1. Copia o instalador para uma pasta NOVA e exclusiva `<dados>/updates/install-<aleatório>/Toonix-Setup.exe`
   (`tempfile.mkdtemp`: nome imprevisível, criada agora; nunca reaproveitada).
2. Abre a cópia com `CreateFileW` compartilhando só LEITURA: enquanto o handle está aberto nenhum processo consegue
   escrever, renomear ou apagar a cópia (testado de verdade: `test_locked_copy_cannot_be_changed_renamed_or_deleted`).
3. Reconfere tamanho e SHA-256 lendo PELO MESMO handle. Divergiu → nada roda, pasta apagada, estado `failed`.
4. Executa só a cópia (`/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /TOONIXRELAUNCH=1 /TOONIXPID=<pid> /LOG=...`),
   com o handle ainda aberto; o original baixado nunca é executado. Depois que o processo sobe, o Windows não deixa
   escrever num executável em uso. Instalador que morre em 2 s ou não inicia → pasta apagada, `ready` com o erro,
   o Toonix continua aberto.
5. Iniciado: o Toonix fecha do jeito normal (`quit_for_installer`: fecha a janela ou Ctrl+C no modo navegador).
   O `.iss` espera o processo `TOONIXPID` sair (até 60 s; `CloseApplications` como reserva), instala por cima
   (mesmo `AppId`) e só reabre o Toonix se a instalação terminou bem. Pastas `install-*` somem no próximo início.

Capítulos (M12b3d): o reinício da atualização não apaga capítulo nenhum. Prontos fora de projeto voltam como
"guardados" (Abrir/Descartar); em andamento voltam como interrompidos (Retomar). Ver `toonix/api/batches.py`.

Dados: o instalador só escreve na pasta do programa (`{app}`); projetos, capítulos salvos, configurações, chaves,
modelos e o perfil da janela (idioma, `localStorage`) ficam em `%LOCALAPPDATA%\Toonix` e não são tocados.

Limites conhecidos:
- Instalador interrompido à força no meio da cópia deixa a pasta do PROGRAMA misturada (dados intactos). No teste o
  app abriu e uma nova atualização consertou; com versões muito diferentes pode não abrir: rodar o instalador à mão.
- Depois que o Toonix fecha, a cópia fica protegida só por estar em execução e pela permissão da pasta do usuário:
  um processo do MESMO usuário ainda poderia renomeá-la (fora do modelo de ameaça: ele já poderia alterar o programa).
- Instaladores baixados em `<dados>/updates` (~140 MB cada): antes de rodar o instalador, o Toonix grava
  `updates/installed.json` (versão de origem, versão de destino e arquivo). No início seguinte, se a versão aberta é
  a de destino e continua aberta por 60 s, os instaladores mais antigos são apagados; o da versão atual fica (serve
  para reparar a instalação). Atualização que falhou ou foi desfeita mantém todos os arquivos. Ver
  `toonix/api/updates.py`.

## Instalação no Linux (M12b3c)

AppImage (`update.launch_appimage`, depois de `update.installable`); alvo = `$APPIMAGE` (caminho absoluto, arquivo
comum, não link; senão 503 e nada muda):
1. Abre o download com `O_NOFOLLOW` e confere pelo descritor que é arquivo comum.
2. Copia para um arquivo novo na MESMA pasta do AppImage (`.<nome>.new-<aleatório>`, `mkstemp`) calculando tamanho e
   SHA-256 dos bytes enquanto grava (`fsync`): o que foi verificado é exatamente o que vai para o lugar.
   Divergiu → arquivo novo apagado, AppImage intacto, estado `failed`.
3. `chmod 755`; o atual vira `<nome>.previous` (hard link; cópia se o sistema de arquivos não tiver) e
   `os.replace` (atômico) põe o novo no lugar. O Toonix aberto continua usando o arquivo antigo montado até sair.
   Pasta sem permissão de escrita → 503, nada muda.
4. Um `/bin/sh` em sessão própria espera o PID do Toonix sair (até 60 s; se ainda estiver aberto, desiste) e abre
   o AppImage novo, sem `APPIMAGE`/`APPDIR`/`ARGV0`/`OWD` e com o `LD_LIBRARY_PATH` original (PyInstaller).
   Falha ao iniciar o `sh` → 503 dizendo que a versão nova já está instalada (abrir à mão).
5. O Toonix fecha (`quit_for_installer`).

Voltar à versão anterior à mão: `mv Toonix.AppImage.previous Toonix.AppImage` (na pasta do AppImage).
Não há volta automática se a versão nova não abrir.

`.deb`: o Toonix nunca instala (apt exige root). O botão Instalar não pede confirmação nem fecha nada: a resposta
é 503 com `sudo apt install <arquivo verificado em <dados>/updates>`. Um processo do mesmo usuário pode alterar esse
arquivo antes do comando (fora do modelo de ameaça).

## Atualizações diferenciais (patch, desde a 0.1.3)

Objetivo: uma correção pequena baixa só os arquivos que mudaram, não o instalador inteiro. Código:
`toonix/patcher.py` (formato, aplicação, rollback, recuperação), `toonix/update.py` (campo `patches` do manifesto),
`toonix/api/updates.py` (escolha e fluxo), `packaging/make_patch.py` (gerar), `packaging/launcher.py` (`--wait-pid`).

Onde vale: só `windows-x64` (pasta do programa por usuário, gravável). O AppImage é um arquivo único e o `.deb` é do
apt: os dois recebem sempre o pacote completo. Instalação "para todos os usuários" (Arquivos de Programas sem
permissão de escrita) também recebe o completo.

Empacotamento: o código do Toonix fica como `.py` em `_internal/toonix/` (`module_collection_mode={"toonix": "py"}`
no `packaging/toonix.spec`), fora do `Toonix.exe`. Uma correção no código troca poucos `.py`; o exe (28 MB) só
muda quando muda o PyInstaller, o `launcher.py` ou as bibliotecas Python empacotadas no PYZ.

Manifesto (campo opcional, ignorado pelos apps até a 0.1.2):

```json
"windows-x64": {"url": "https://.../Toonix-Setup-0.1.4.exe", "size": 142000000, "sha256": "<64 hex>",
  "patches": [{"from": "0.1.3", "url": "https://.../Toonix-patch-0.1.3-to-0.1.4-windows-x64.zip",
               "size": 41000, "sha256": "<64 hex>"}]}
```

Cadeia de confiança: assinatura Ed25519 do manifesto → tamanho e SHA-256 do zip → dentro do zip, o índice completo
da versão nova (caminho → tamanho, SHA-256) e o SHA-256 antigo de cada arquivo trocado ou removido. Caminhos com
`..`, absolutos, com `\`, `:` ou na pasta de trabalho são recusados.

Escolha (automática, ao verificar): patch se existe um com `from` = versão instalada, a pasta é gravável e o zip
tem no máximo 60% do pacote completo; senão, completo. Na instalação, se a pasta não confere com a versão de
origem (arquivo alterado ou corrompido), falta espaço ou a troca falha, nada fica mudado (ou tudo volta) e a oferta
passa para o pacote completo.

Aplicação (`<pasta do programa>/.toonix-update/`):

1. conferência prévia: todo arquivo que o patch não traz deve bater com o índice; os trocados, com o SHA antigo;
2. espaço livre ≥ arquivos novos + 64 MB; extração em `staged/` com SHA-256 de cada arquivo;
3. diário `journal.json` = `swapping`; cada arquivo antigo é RENOMEADO para `backup/` e o novo renomeado para o lugar
   (renomear funciona com o `Toonix.exe` e DLLs em uso; sobrescrever não). Os arquivos de início (`toonix/patcher.py`,
   `__main__.py`, `__init__.py`, `Toonix.exe`...) vão por último;
4. conferência final (SHA-256 dos trocados, presença e tamanho de todos); erro em 3–4 = rollback na hora;
5. diário `applied`; o Toonix fecha e o novo abre (`Toonix.exe --wait-pid <pid antigo>`).

Recuperação (`patcher.recover`, no início, com a trava de instância): diário em `swapping` (queda no meio) = rollback
e reinício; em `applied` = conta inícios; o app confirma depois de 60 s aberto (apaga o backup); 3 inícios sem
confirmação = rollback. Resultado mostrado em Configurações → Atualizações. Limite: um `Toonix.exe` novo que não
consegue nem iniciar o Python não roda a recuperação: reinstalar com o instalador completo (que limpa
`_internal` e `.toonix-update`, `[InstallDelete]` no `toonix.iss`).

### Publicar um patch

1. Guardar a pasta `dist\Toonix` de cada versão publicada (ex.: `%USERPROFILE%\Downloads	oonix-builds\windows-X.Y.Z`):
   ela é a origem do próximo patch e precisa ser a mesma do instalador publicado.
2. `.venv313\Scripts\python.exe packaging\make_patch.py <pasta X.Y.Z> dist\Toonix --from X.Y.Z --to <nova>
   --out dist\patches --url-base https://github.com/toonix-labs/toonix-releases/releases/download/v<nova>/`
   imprime a entrada para `patches` (e o tamanho comparado ao programa).
3. Subir o zip junto dos pacotes completos na release `v<nova>`, colar a entrada no manifesto e assinar como sempre.

