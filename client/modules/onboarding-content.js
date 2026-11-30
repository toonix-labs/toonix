/* Content of the guided tutorial (onboarding.js): chapters, steps and the learning-centre topics, in Brazilian
 * Portuguese (default) and English. Kept apart from i18n-pt.js on purpose: these are paragraphs, not UI labels, and
 * they are shown in the user's language as written (the tutorial card is marked data-no-i18n).
 *
 * A step:  { id, chapter, view?, cat?, target?: [css selectors, first visible wins], title: {pt, en}, body: {pt, en} }
 *   view   screen to open first: "home" | "main" | "plugins" | "settings" | "store" (workspace-app.js views)
 *   cat    Settings category to open (settings-page.js CATEGORIES)
 *   target element(s) of the real interface to highlight; when none is on screen the card shows in the centre
 * Bodies are static HTML written here (never user data). External links open in the system browser.
 *
 * NVIDIA facts checked on the official pages on 2026-11-30 (docs.api.nvidia.com/nim/docs/api-quickstart, the NIM
 * FAQ on forums.developer.nvidia.com): "Get API Key" on a model page of build.nvidia.com, e-mail → sign in or set a
 * password, membership of the free NVIDIA Developer Program, free access meant for prototyping/evaluation with limits
 * shown in the account, production needs an NVIDIA AI Enterprise licence. Not stated there, so never claimed here:
 * a key prefix, a number for the limits, a fixed page of keys. Re-check before changing this text (docs/ONBOARDING.md). */

const NVIDIA_HOME = "https://build.nvidia.com";
const NVIDIA_QUICKSTART = "https://docs.api.nvidia.com/nim/docs/api-quickstart";
const link = (href, text) => `<a href="${href}" target="_blank" rel="noopener noreferrer">${text}</a>`;

export const CHAPTERS = {
  1: { pt: "Conhecendo o Toonix", en: "Getting to know Toonix" },
  2: { pt: "Criando seu primeiro projeto", en: "Creating your first project" },
  3: { pt: "Processamento automático", en: "Automatic processing" },
  4: { pt: "Editando e revisando", en: "Editing and reviewing" },
  5: { pt: "Salvando e exportando", en: "Saving and exporting" },
  6: { pt: "Recursos adicionais", en: "More features" },
  nvidia: { pt: "Configurando a NVIDIA API", en: "Setting up the NVIDIA API" },
};

export const STEPS = [
  // ---- 1. Getting to know Toonix ---------------------------------------------------------------
  { id: "intro.welcome", chapter: 1, view: "home",
    title: { pt: "Bem-vindo ao tutorial", en: "Welcome to the tutorial" },
    body: {
      pt: "<p>Vamos passar pela interface de verdade: cada passo destaca um ponto da tela e explica o que ele faz.</p>"
        + "<p>Use <b>Próximo</b> e <b>Voltar</b>. <b>Continuar depois</b> guarda onde você parou; o × encerra (o tutorial "
        + "continua disponível na tela inicial).</p><p>Pode clicar na interface durante o tutorial: nada é feito sozinho.</p>",
      en: "<p>We will walk through the real interface: each step highlights a spot on the screen and explains it.</p>"
        + "<p>Use <b>Next</b> and <b>Back</b>. <b>Continue later</b> keeps your place; × ends it (the tutorial stays on the "
        + "home screen).</p><p>You can click the interface during the tutorial: nothing is done for you.</p>",
    } },
  { id: "intro.topbar", chapter: 1, view: "home", target: [".topbar"],
    title: { pt: "A barra superior", en: "The top bar" },
    body: {
      pt: "<p>Fica sempre visível. À esquerda, as três telas de trabalho: <b>Limpeza</b> (apagar o texto das páginas), "
        + "<b>Plugins</b> (como a Tradução) e <b>Lado a lado</b> (as duas juntas).</p><p>À direita: Projetos, Tarefas, Loja, "
        + "Layout, tema claro/escuro, Abrir página, Exportar e a engrenagem das Configurações.</p>",
      en: "<p>Always visible. On the left, the three work screens: <b>Cleaner</b> (erase the text of the pages), "
        + "<b>Plugins</b> (such as Translation) and <b>Side by side</b> (both at once).</p><p>On the right: Projects, Tasks, Store, "
        + "Layout, light/dark theme, Open page, Export and the Settings gear.</p>",
    } },
  { id: "intro.projects", chapter: 1, view: "home", target: ["#projectsButton"],
    title: { pt: "Onde ficam os projetos", en: "Where projects live" },
    body: {
      pt: "<p><b>Projetos</b> abre esta galeria: cada projeto é um capítulo com páginas originais, páginas limpas, textos e "
        + "traduções. É a tela inicial do Toonix.</p>",
      en: "<p><b>Projects</b> opens this gallery: each project is a chapter with its original pages, cleaned pages, text and "
        + "translations. It is Toonix's start screen.</p>",
    } },
  { id: "intro.settings", chapter: 1, view: "home", target: ["#settingsButton"],
    title: { pt: "Configurações", en: "Settings" },
    body: {
      pt: "<p>A engrenagem abre as <b>Configurações</b>: idioma, cores, motor de tradução, provedores de IA, desempenho e "
        + "o Dicionário de ferramentas (todas as teclas de atalho).</p><p>O Toonix já escolheu valores recomendados para este "
        + "computador. Você pode mudar tudo depois.</p>",
      en: "<p>The gear opens <b>Settings</b>: language, colours, translation engine, AI providers, performance and the "
        + "Tool dictionary (every shortcut).</p><p>Toonix already picked recommended values for this computer. You can "
        + "change everything later.</p>",
    } },
  { id: "intro.tools", chapter: 1, view: "main", target: [".tool-rail"],
    title: { pt: "As ferramentas", en: "The tools" },
    body: {
      pt: "<p>Na tela de Limpeza, a trilha da esquerda tem as ferramentas da página: mão (mover), pincel (marcar o que "
        + "apagar), borracha, reparo (trazer de volta o original), reconstrução por IA e conta-gotas.</p><p>Passe o mouse "
        + "sobre qualquer botão para ver o nome e a tecla.</p>",
      en: "<p>On the Cleaner screen, the left rail holds the page tools: hand (pan), brush (mark what to erase), eraser, "
        + "repair (bring the original back), AI reconstruct and eyedropper.</p><p>Hover any button to see its name and key.</p>",
    } },

  // ---- 2. Creating your first project ------------------------------------------------------------
  { id: "project.new", chapter: 2, view: "home", target: ['[data-page="home"] [data-g="new"]'],
    title: { pt: "Criar um projeto", en: "Create a project" },
    body: {
      pt: "<p>Clique em <b>+ Novo projeto</b> e dê um nome (por exemplo, <i>Minha série · Cap. 1</i>).</p><p>Um projeto "
        + "guarda um capítulo. Para vários capítulos da mesma obra, crie um projeto por capítulo e junte-os numa "
        + "<b>Série</b> (botão no cartão do projeto): eles passam a dividir a Memória de tradução.</p>",
      en: "<p>Click <b>+ New project</b> and give it a name (for example, <i>My series · Ch. 1</i>).</p><p>A project holds "
        + "one chapter. For several chapters of the same work, make one project per chapter and group them in a "
        + "<b>Series</b> (button on the project card): they then share the Translation memory.</p>",
    } },
  { id: "project.import", chapter: 2, view: "main", target: ["#chapterButton", "#uploadArea"],
    title: { pt: "Importar as páginas", en: "Import the pages" },
    body: {
      pt: "<p>Com o projeto aberto, use <b>Escolher pasta do capítulo</b> e selecione a pasta com as páginas (qualquer "
        + "quantidade). Para uma página só, arraste-a para a área acima.</p><p>A ordem segue o nome dos arquivos "
        + "(<i>2</i> vem antes de <i>10</i>). Dica: numere as páginas, como <i>001.png, 002.png…</i></p>",
      en: "<p>With the project open, use <b>Choose chapter folder</b> and pick the folder with the pages (any number). "
        + "For a single page, drop it on the area above.</p><p>Pages follow the file names (<i>2</i> comes before "
        + "<i>10</i>). Tip: number them, like <i>001.png, 002.png…</i></p>",
    } },
  { id: "project.formats", chapter: 2, view: "main", target: ["#uploadArea"],
    title: { pt: "Formatos aceitos", en: "Accepted formats" },
    body: {
      pt: "<p>Imagens <b>PNG</b>, <b>JPG/JPEG</b>, <b>WEBP</b> e <b>BMP</b>. Páginas longas de webtoon funcionam; páginas "
        + "vizinhas da mesma largura são tratadas juntas, para que balões cortados entre duas imagens saiam inteiros.</p>"
        + "<p>Um projeto inteiro (com textos e traduções) também pode ser aberto de um arquivo <b>.wcu</b>: botão "
        + "<b>Importar .wcu</b> na galeria.</p>",
      en: "<p><b>PNG</b>, <b>JPG/JPEG</b>, <b>WEBP</b> and <b>BMP</b> images. Long webtoon pages work; neighbouring pages of "
        + "the same width are handled together, so balloons cut between two images come out whole.</p><p>A whole project "
        + "(with text and translations) can also be opened from a <b>.wcu</b> file: <b>Import .wcu</b> in the gallery.</p>",
    } },

  // ---- 3. Automatic processing ----------------------------------------------------------------------
  { id: "auto.pipeline", chapter: 3, view: "main", target: ['[data-tour="process-chapter"]', "#uploadArea"],
    title: { pt: "Processar o capítulo", en: "Process the chapter" },
    body: {
      pt: "<p>Depois de importar, <b>Processar capítulo</b> faz o trabalho pesado neste computador, página por página:</p>"
        + "<ol><li><b>Detecção de balões</b>: encontra balões e textos soltos.</li><li><b>OCR</b>: lê o texto de cada balão.</li>"
        + "<li><b>Tradução</b>: traduz com o motor escolhido.</li><li><b>Limpeza</b>: apaga o texto original e refaz o fundo.</li>"
        + "<li><b>Letreiramento</b>: coloca a tradução no balão.</li><li><b>Revisão</b>: mostra só as páginas que precisam de você.</li></ol>",
      en: "<p>After importing, <b>Process chapter</b> does the heavy work on this computer, page by page:</p>"
        + "<ol><li><b>Balloon detection</b>: finds balloons and free text.</li><li><b>OCR</b>: reads the text of each balloon.</li>"
        + "<li><b>Translation</b>: translates with the chosen engine.</li><li><b>Cleaning</b>: erases the original text and rebuilds the background.</li>"
        + "<li><b>Lettering</b>: places the translation in the balloon.</li><li><b>Review</b>: shows only the pages that need you.</li></ol>",
    } },
  { id: "auto.connect", chapter: 3, view: "main", target: ['[data-tour="process-chapter"]', ".tool-rail"],
    title: { pt: "Como as etapas se ligam", en: "How the steps connect" },
    body: {
      pt: "<p>Cada etapa usa o resultado da anterior: sem balão detectado não há texto para ler; sem texto lido não há o "
        + "que traduzir. Por isso, quando algo sai errado, corrija na etapa onde começou (um balão não encontrado, uma "
        + "leitura errada) e as seguintes se ajustam.</p><p>A limpeza roda na sua máquina; nada é enviado para fora a menos "
        + "que você escolha um provedor de IA externo para traduzir.</p>",
      en: "<p>Each step uses the result of the one before: no detected balloon, no text to read; no text read, nothing to "
        + "translate. So when something goes wrong, fix it where it started (a missed balloon, a misread line) and the "
        + "next steps follow.</p><p>Cleaning runs on your machine; nothing leaves it unless you pick an external AI "
        + "provider to translate.</p>",
    } },
  { id: "auto.engine", chapter: 3, view: "settings", cat: "translation", target: ['[data-client="translateEngine"]'],
    title: { pt: "O motor de tradução", en: "The translation engine" },
    body: {
      pt: "<p>O padrão é o <b>Argos Translate</b>: offline, gratuito e roda no processador. O modelo dele é baixado uma "
        + "vez, só depois que você confirma o tamanho.</p><p>Também há o Google (online) e <b>Sua chave de API</b>, que "
        + "usa um provedor de IA externo, como a NVIDIA (capítulo opcional deste tutorial).</p>",
      en: "<p>The default is <b>Argos Translate</b>: offline, free, runs on the CPU. Its model is downloaded once, only after "
        + "you confirm the size.</p><p>There are also Google (online) and <b>Your API key</b>, which uses an external AI "
        + "provider such as NVIDIA (optional chapter of this tutorial).</p>",
    } },

  // ---- 4. Editing and reviewing ------------------------------------------------------------------
  { id: "edit.plugin", chapter: 4, view: "plugins", target: [".plugin-area"],
    title: { pt: "A tela de Tradução", en: "The Translation screen" },
    body: {
      pt: "<p>Textos e balões são editados no plugin <b>Tradução</b>, na tela Plugins. Se ele ainda não aparece, instale "
        + "pela <b>Loja</b> (é oficial e gratuito).</p><p>À esquerda fica a página; à direita, o painel de Regiões com "
        + "cada balão.</p>",
      en: "<p>Text and balloons are edited in the <b>Translation</b> plugin, on the Plugins screen. If it is not there yet, "
        + "install it from the <b>Store</b> (official and free).</p><p>The page is on the left; the Regions panel with every "
        + "balloon is on the right.</p>",
    } },
  { id: "edit.select", chapter: 4, view: "plugins", target: [".rg-panel", ".plugin-area"],
    title: { pt: "Selecionar um balão e corrigir", en: "Select a balloon and fix it" },
    body: {
      pt: "<p>Clique num balão na página ou na lista de Regiões. Aparecem o <b>texto original</b> (lido pelo OCR) e a "
        + "<b>tradução</b>.</p><ul><li>Tradução estranha: edite o texto traduzido direto.</li><li>Leitura errada (OCR): "
        + "corrija o original e traduza aquela linha de novo.</li></ul>",
      en: "<p>Click a balloon on the page or in the Regions list. You see the <b>original text</b> (read by OCR) and the "
        + "<b>translation</b>.</p><ul><li>Odd translation: edit the translated text directly.</li><li>Misread (OCR): fix the "
        + "original and translate that line again.</li></ul>",
    } },
  { id: "edit.text", chapter: 4, view: "plugins", target: [".tr-translate", ".plugin-area"],
    title: { pt: "Ajustar o texto no balão", en: "Adjust the text in the balloon" },
    body: {
      pt: "<p>Fonte, tamanho, negrito, alinhamento e posição de cada balão são ajustados no editor; mudar um balão não "
        + "muda os outros. O menu <b>Traduzir</b> traduz a página, o capítulo ou só o que falta.</p><p><b>Ler capítulo</b> "
        + "mostra tudo em rolagem contínua, como o leitor vai ver.</p>",
      en: "<p>Font, size, bold, alignment and position of each balloon are set in the editor; changing one balloon leaves "
        + "the others alone. The <b>Translate</b> menu translates the page, the chapter or just what is missing.</p>"
        + "<p><b>Read chapter</b> shows everything in one scroll, as the reader will see it.</p>",
    } },
  { id: "edit.cleanup", chapter: 4, view: "main", target: [".tool-rail"],
    title: { pt: "Retoques na imagem", en: "Retouching the image" },
    body: {
      pt: "<p>Sobrou um pedaço de letra? Na Limpeza, marque com o <b>pincel</b> e limpe de novo. Apagou demais? O "
        + "<b>reparo</b> traz de volta os pixels originais. Uma marca d'água ou objeto: <b>reconstrução por IA</b>.</p>"
        + "<p>Ctrl+Z desfaz.</p>",
      en: "<p>A bit of lettering left? On the Cleaner, mark it with the <b>brush</b> and clean again. Erased too much? "
        + "<b>Repair</b> brings the original pixels back. A watermark or object: <b>AI reconstruct</b>.</p><p>Ctrl+Z undoes.</p>",
    } },

  // ---- 5. Saving and exporting ---------------------------------------------------------------------
  { id: "export.save", chapter: 5, view: "home", target: ['[data-page="home"] [data-g="grid"]'],
    title: { pt: "Salvar o projeto", en: "Saving the project" },
    body: {
      pt: "<p>O projeto é <b>salvo sozinho</b> enquanto você trabalha (e <b>Ctrl+S</b> salva na hora). Cada salvamento vira "
        + "uma versão que pode ser restaurada em <b>Versões</b>, no cartão do projeto.</p>",
      en: "<p>The project <b>saves itself</b> while you work (and <b>Ctrl+S</b> saves at once). Every save becomes a version "
        + "you can restore under <b>Versions</b> on the project card.</p>",
    } },
  { id: "export.formats", chapter: 5, view: "main", target: ["#downloadTop", "#downloadChapterButton"],
    title: { pt: "Exportar o resultado", en: "Exporting the result" },
    body: {
      pt: "<p>Formatos disponíveis:</p><ul><li><b>Baixar ZIP do capítulo</b>: todas as páginas finais, depois da revisão.</li>"
        + "<li><b>Exportar como tiras longas</b>: páginas emendadas no formato de webtoon.</li><li><b>PNG</b> da página atual "
        + "(<b>Exportar</b>, no alto).</li><li><b>.wcu</b>: o projeto inteiro, para abrir em outro computador.</li></ul>",
      en: "<p>Available formats:</p><ul><li><b>Download chapter ZIP</b>: every final page, after review.</li><li><b>Export as long strips</b>: "
        + "pages joined in webtoon format.</li><li><b>PNG</b> of the current page (<b>Export</b>, top right).</li><li><b>.wcu</b>: "
        + "the whole project, to open on another computer.</li></ul>",
    } },
  { id: "export.difference", chapter: 5, view: "home", target: ['[data-page="home"] [data-g="grid"]'],
    title: { pt: "Salvar ≠ exportar", en: "Save ≠ export" },
    body: {
      pt: "<p><b>Salvar</b> guarda o projeto <b>editável</b> (textos, balões, máscaras): só o Toonix abre.</p><p><b>Exportar</b> "
        + "gera as <b>imagens finais</b> para publicar ou ler: não dá para editar o texto delas depois. Mantenha o projeto "
        + "para poder corrigir e exportar de novo.</p>",
      en: "<p><b>Saving</b> keeps the <b>editable</b> project (text, balloons, masks): only Toonix opens it.</p><p><b>Exporting</b> "
        + "makes the <b>final images</b> to publish or read: their text cannot be edited afterwards. Keep the project so "
        + "you can fix and export again.</p>",
    } },

  // ---- 6. More features ---------------------------------------------------------------------------------
  { id: "more.memory", chapter: 6, view: "settings", cat: "translation", target: ["[data-tm]", '[data-cat="translation"]'],
    title: { pt: "Glossário e Memória de tradução", en: "Glossary and Translation memory" },
    body: {
      pt: "<p>A <b>Memória de tradução</b> lembra as linhas que você aprovou e as reaproveita. O <b>glossário</b> da série "
        + "mantém nomes e termos iguais em todos os capítulos.</p>",
      en: "<p>The <b>Translation memory</b> remembers the lines you approved and reuses them. The series <b>glossary</b> "
        + "keeps names and terms the same in every chapter.</p>",
    } },
  { id: "more.review", chapter: 6, view: "main", target: ['[data-tour="process-chapter"]', ".tool-rail"],
    title: { pt: "Revisão inteligente", en: "Smart review" },
    body: {
      pt: "<p>Depois de processar, o painel mostra as páginas que pedem atenção. <b>Próxima página a revisar</b> leva até a "
        + "próxima; <b>Marcar como revisada</b> tira a página da lista.</p>",
      en: "<p>After processing, the panel lists the pages that need attention. <b>Next page to review</b> goes to the next "
        + "one; <b>Mark reviewed</b> takes it off the list.</p>",
    } },
  { id: "more.ai", chapter: 6, view: "settings", cat: "ai", target: ['[data-cat="ai"]'],
    title: { pt: "Recursos de IA", en: "AI features" },
    body: {
      pt: "<p>Tudo funciona <b>sem internet e sem chave</b>. Se quiser traduções com modelos de IA maiores, cadastre um "
        + "provedor aqui (NVIDIA, OpenAI, Gemini, OpenRouter…) com a sua própria chave. O <b>Roteador inteligente</b> escolhe "
        + "entre os provedores que você ligou.</p>",
      en: "<p>Everything works <b>offline and without a key</b>. For translations with larger AI models, add a provider "
        + "here (NVIDIA, OpenAI, Gemini, OpenRouter…) with your own key. The <b>Smart AI Router</b> picks among the "
        + "providers you turned on.</p>",
    } },
  { id: "more.end", chapter: 6, view: "home", target: ['[data-page="home"] [data-g="learn"]'],
    title: { pt: "Pronto!", en: "Done!" },
    body: {
      pt: "<p>Você já sabe o caminho: criar o projeto, importar, processar, revisar e exportar.</p><p>A seção <b>Aprenda a "
        + "usar o Toonix</b> fica aqui na tela inicial: dá para refazer o tutorial inteiro ou só um tema, como "
        + "<b>Configurar a NVIDIA API</b>.</p>",
      en: "<p>You know the way now: create the project, import, process, review and export.</p><p>The <b>Learn to use "
        + "Toonix</b> section stays here on the home screen: run the whole tutorial again or a single topic, such as "
        + "<b>Set up the NVIDIA API</b>.</p>",
    } },

  // ---- NVIDIA API (optional) ---------------------------------------------------------------------
  { id: "nvidia.what", chapter: "nvidia", view: "settings", cat: "ai", target: ['[data-p="nvidia"]', '[data-cat="ai"]'],
    title: { pt: "O que é a NVIDIA API", en: "What the NVIDIA API is" },
    body: {
      pt: "<p>A NVIDIA oferece modelos de IA hospedados (NVIDIA NIM, no catálogo <b>build.nvidia.com</b>). O Toonix pode "
        + "usá-los para traduzir, o que costuma dar frases mais naturais, dependendo do modelo.</p><p>É <b>opcional</b>: "
        + "sem ela, o Toonix continua traduzindo offline.</p>",
      en: "<p>NVIDIA offers hosted AI models (NVIDIA NIM, in the <b>build.nvidia.com</b> catalog). Toonix can use them to "
        + "translate, which often gives more natural sentences, depending on the model.</p><p>It is <b>optional</b>: without "
        + "it, Toonix keeps translating offline.</p>",
    } },
  { id: "nvidia.account", chapter: "nvidia", view: "settings", cat: "ai", target: ['[data-p="nvidia"]'],
    title: { pt: "Passo 1 · Criar a conta", en: "Step 1 · Create the account" },
    body: {
      pt: `<p>Abra ${link(NVIDIA_HOME, "build.nvidia.com")} no navegador e escolha um modelo de conversa (chat) no catálogo.</p>`
        + "<p>Na página do modelo, clique em <b>Get API Key</b> e digite seu e-mail. Se já tem conta NVIDIA, faça login; "
        + "se não, crie uma senha. Ao se cadastrar você entra no <b>NVIDIA Developer Program</b>, que é gratuito.</p>"
        + "<p>Em modelos de outras empresas pode aparecer um aviso: <b>Acknowledge &amp; Continue</b>.</p>",
      en: `<p>Open ${link(NVIDIA_HOME, "build.nvidia.com")} in the browser and pick a chat model in the catalog.</p>`
        + "<p>On the model page, click <b>Get API Key</b> and type your e-mail. If you have an NVIDIA account, sign in; if "
        + "not, set a password. Signing up makes you a member of the free <b>NVIDIA Developer Program</b>.</p>"
        + "<p>Third-party models may show a notice: <b>Acknowledge &amp; Continue</b>.</p>",
    } },
  { id: "nvidia.key", chapter: "nvidia", view: "settings", cat: "ai", target: ['[data-p="nvidia"]'],
    title: { pt: "Passo 2 · Gerar a chave (API Key)", en: "Step 2 · Generate the key (API Key)" },
    body: {
      pt: "<p>A <b>API</b> é a porta pela qual programas como o Toonix pedem uma tradução ao modelo. A <b>chave</b> diz à "
        + "NVIDIA que o pedido é seu.</p><p>Depois do login, a página do modelo mostra a chave numa janela com <b>Copy "
        + "Key</b>. Copie e guarde em lugar seguro.</p>"
        + `<p>Guia oficial: ${link(NVIDIA_QUICKSTART, "NVIDIA NIM · API quickstart")}.</p>`,
      en: "<p>The <b>API</b> is the door through which programs such as Toonix ask the model for a translation. The <b>key</b> "
        + "tells NVIDIA the request is yours.</p><p>After signing in, the model page shows the key in a window with "
        + "<b>Copy Key</b>. Copy it and keep it somewhere safe.</p>"
        + `<p>Official guide: ${link(NVIDIA_QUICKSTART, "NVIDIA NIM · API quickstart")}.</p>`,
    } },
  { id: "nvidia.configure", chapter: "nvidia", view: "settings", cat: "ai", target: ['[data-p="nvidia"] [data-f="api_key"]', '[data-p="nvidia"]'],
    title: { pt: "Passo 3 · Configurar no Toonix", en: "Step 3 · Set it up in Toonix" },
    body: {
      pt: "<p>Nesta linha <b>NVIDIA</b>:</p><ol><li>Cole a chave no campo destacado.</li><li>Clique em <b>Listar modelos</b> "
        + "e escolha um modelo de conversa no campo Modelo (ou digite o nome).</li><li>Clique em <b>Salvar</b>.</li></ol>"
        + "<p>A chave fica no <b>cofre do sistema</b> (Gerenciador de Credenciais do Windows, chaveiro no Linux) quando ele "
        + "existe; a tela mostra só os últimos caracteres.</p>",
      en: "<p>On this <b>NVIDIA</b> row:</p><ol><li>Paste the key in the highlighted field.</li><li>Click <b>List models</b> "
        + "and pick a chat model in the Model field (or type its name).</li><li>Click <b>Save</b>.</li></ol><p>The key goes "
        + "to the <b>system vault</b> (Windows Credential Manager, keyring on Linux) when there is one; the screen shows only "
        + "its last characters.</p>",
    } },
  { id: "nvidia.test", chapter: "nvidia", view: "settings", cat: "ai", target: ['[data-p="nvidia"] [data-a="test"]', '[data-p="nvidia"]'],
    title: { pt: "Passo 4 · Testar a conexão", en: "Step 4 · Test the connection" },
    body: {
      pt: "<p>Salvar não prova que funciona. <b>Testar conexão</b> faz um pedido real e mínimo (duas linhas curtas) com a "
        + "chave e o modelo.</p><ul><li><b>Conectado</b>: a NVIDIA respondeu e a tela mostra a tradução de teste.</li><li><b>Chave ainda não conferida</b>: "
        + "a NVIDIA só confere a chave quando traduz; escolha um modelo e teste de novo.</li><li><b>Chave recusada (401)</b>: "
        + "copie a chave de novo.</li><li><b>Modelo indisponível para esta chave</b>: escolha outro modelo da lista.</li>"
        + "<li><b>Limite de requisições atingido</b>: espere e tente depois.</li><li><b>Sem conexão com o provedor</b>: confira a internet.</li></ul>",
      en: "<p>Saving does not prove it works. <b>Test connection</b> makes a real, tiny request (two short lines) with the key "
        + "and model.</p><ul><li><b>Connected</b>: NVIDIA answered and the test translation is shown.</li><li><b>Key not checked yet</b>: NVIDIA "
        + "checks the key only when it translates; pick a model and test again.</li><li><b>Key refused (401)</b>: copy the key "
        + "again.</li><li><b>Model unavailable for this key</b>: pick another model from the list.</li><li><b>Request limit "
        + "reached</b>: wait and try later.</li><li><b>No connection to the provider</b>: check the internet.</li></ul>",
    } },
  { id: "nvidia.use", chapter: "nvidia", view: "settings", cat: "translation", target: ['[data-client="translateEngine"]'],
    title: { pt: "Usar a NVIDIA para traduzir", en: "Translate with NVIDIA" },
    body: {
      pt: "<p>Para traduzir com ela, escolha <b>Sua chave de API</b> neste motor de tradução. A NVIDIA vira o provedor "
        + "padrão (ou entra no Roteador inteligente com os outros que você ligar).</p>",
      en: "<p>To translate with it, pick <b>Your API key</b> in this translation engine. NVIDIA becomes the default provider "
        + "(or joins the Smart AI Router with the others you turn on).</p>",
    } },
  { id: "nvidia.terms", chapter: "nvidia", view: "settings", cat: "ai", target: ['[data-p="nvidia"]'],
    title: { pt: "Passo 5 · O que saber", en: "Step 5 · Good to know" },
    body: {
      pt: "<ul><li>Precisa de <b>internet</b>: o texto dos balões vai para a NVIDIA para ser traduzido.</li><li>O acesso "
        + "gratuito da NVIDIA é para <b>avaliação e protótipos</b>, com <b>limites de uso</b> que ela define (veja na sua "
        + "conta em build.nvidia.com). Uso em produção pode exigir licença paga.</li><li>Modelos e condições podem "
        + "<b>mudar</b> sem aviso.</li><li>A chave é <b>pessoal</b>: não compartilhe. O Toonix só a envia à NVIDIA; ela não "
        + "aparece em logs nem no relatório de diagnóstico.</li></ul>",
      en: "<ul><li>Needs the <b>internet</b>: the balloon text goes to NVIDIA to be translated.</li><li>NVIDIA's free access is "
        + "for <b>evaluation and prototyping</b>, with <b>usage limits</b> it sets (see your account at build.nvidia.com). "
        + "Production use may need a paid licence.</li><li>Models and terms may <b>change</b> without notice.</li><li>The key "
        + "is <b>personal</b>: do not share it. Toonix sends it only to NVIDIA; it is not in logs nor in the diagnostic report.</li></ul>",
    } },
];

// Learning centre topics → the steps they run. "full" = chapters 1-6 (NVIDIA stays optional, offered at the end).
export const TRACKS = {
  full: STEPS.filter(s => typeof s.chapter === "number").map(s => s.id),
  project: STEPS.filter(s => s.chapter === 2).map(s => s.id),
  ai: ["auto.pipeline", "auto.engine", "more.ai"],
  nvidia: STEPS.filter(s => s.chapter === "nvidia").map(s => s.id),
  editing: STEPS.filter(s => s.chapter === 4).map(s => s.id),
  export: STEPS.filter(s => s.chapter === 5).map(s => s.id),
};

export const TOPICS = [
  ["full", { pt: "Tutorial completo", en: "Full tutorial" }],
  ["project", { pt: "Criar o primeiro projeto", en: "Create your first project" }],
  ["ai", { pt: "Configurar tradução por IA", en: "Set up AI translation" }],
  ["nvidia", { pt: "Configurar a NVIDIA API", en: "Set up the NVIDIA API" }],
  ["editing", { pt: "Conhecer as ferramentas de edição", en: "Meet the editing tools" }],
  ["export", { pt: "Exportar projetos", en: "Export projects" }],
];

export const UI = {
  pt: {
    welcomeTitle: "Bem-vindo ao Toonix",
    welcomeLead: "Traduza e limpe mangás, manhwas e webtoons no seu computador.",
    welcomeWhat: "<p>O Toonix encontra os balões, lê o texto, traduz, apaga o original e coloca a tradução no lugar. Depois "
      + "você revisa só o que precisa e exporta as páginas prontas.</p>",
    welcomeReady: "Já deixamos as configurações recomendadas para este computador:",
    welcomeNoPaid: "Nenhum serviço pago foi ligado e nenhum modelo grande é baixado sem você confirmar.",
    start: "Começar tutorial", notNow: "Agora não",
    next: "Próximo", back: "Voltar", finish: "Concluir", later: "Continuar depois", close: "Encerrar tutorial",
    stepOf: (n, total) => `Passo ${n} de ${total}`, chapterOf: (n, total) => `Etapa ${n} de ${total}`,
    learnTitle: "Aprenda a usar o Toonix",
    learnFirst: "Primeira vez usando o Toonix? Aprenda as ferramentas com o tutorial guiado.",
    learnResume: step => `Tutorial pausado em “${step}”.`,
    learnDone: "Tutorial concluído. Pode refazer quando quiser.",
    resume: "Continuar de onde parou", restart: "Começar do início", startFull: "Iniciar tutorial",
    restore: "Restaurar configurações recomendadas",
    restoreConfirm: "Restaurar as configurações recomendadas para este computador?\n\nMuda: velocidade de processamento, "
      + "modo da interface, limpeza do capítulo, motor de tradução (Argos, offline), liberar os modelos quando parado e o "
      + "leitor de texto (OCR). Projetos, chaves de API e provedores não mudam.",
    restored: "Configurações recomendadas restauradas.",
    paused: "Tutorial pausado. Para continuar, use “Aprenda a usar o Toonix” na tela inicial.",
    missingTarget: "Esta parte aparece quando houver um capítulo aberto (ou o plugin instalado). Siga o texto e volte aqui quando quiser.",
    profile: { eco: "Velocidade Eco (menos uso do processador)", balanced: "Velocidade Equilibrada", fast: "Velocidade Rápida" },
    hw: hw => [hw.ram_gb ? `${hw.ram_gb} GB de RAM` : null, hw.logical_cpus ? `${hw.logical_cpus} núcleos lógicos` : null,
      hw.gpu === "cuda" ? "placa NVIDIA (CUDA)" : "sem GPU NVIDIA em uso"].filter(Boolean).join(" · "),
    recLines: rec => [
      UI.pt.profile[rec.profile],
      "Modo Automático (importar, processar e revisar só o que precisa)",
      rec.client.cleanStrategy === "joined" ? "Limpeza do capítulo com páginas unidas" : "Limpeza do capítulo uma página por vez (menos memória)",
      "Tradução offline com Argos (modelo baixado só quando você confirmar)",
      `Modelos de IA liberados da memória após ${Math.round(rec.server.idle_unload_seconds / 60)} min parado`,
    ],
  },
  en: {
    welcomeTitle: "Welcome to Toonix",
    welcomeLead: "Translate and clean manga, manhwa and webtoons on your computer.",
    welcomeWhat: "<p>Toonix finds the balloons, reads the text, translates it, erases the original and letters the translation "
      + "in place. Then you review only what needs you and export the finished pages.</p>",
    welcomeReady: "Recommended settings for this computer are already in place:",
    welcomeNoPaid: "No paid service was turned on, and no large model is downloaded without your confirmation.",
    start: "Start tutorial", notNow: "Not now",
    next: "Next", back: "Back", finish: "Finish", later: "Continue later", close: "End tutorial",
    stepOf: (n, total) => `Step ${n} of ${total}`, chapterOf: (n, total) => `Part ${n} of ${total}`,
    learnTitle: "Learn to use Toonix",
    learnFirst: "First time using Toonix? Learn the tools with the guided tutorial.",
    learnResume: step => `Tutorial paused at “${step}”.`,
    learnDone: "Tutorial finished. Run it again whenever you like.",
    resume: "Continue where you left off", restart: "Start from the beginning", startFull: "Start tutorial",
    restore: "Restore recommended settings",
    restoreConfirm: "Restore the recommended settings for this computer?\n\nChanges: processing speed, interface mode, chapter "
      + "cleaning, translation engine (Argos, offline), freeing the models when idle and the text reader (OCR). Projects, API "
      + "keys and providers do not change.",
    restored: "Recommended settings restored.",
    paused: "Tutorial paused. To continue, use “Learn to use Toonix” on the home screen.",
    missingTarget: "This part shows when a chapter is open (or the plugin is installed). Follow the text and come back whenever you like.",
    profile: { eco: "Eco speed (lighter on the CPU)", balanced: "Balanced speed", fast: "Fast speed" },
    hw: hw => [hw.ram_gb ? `${hw.ram_gb} GB RAM` : null, hw.logical_cpus ? `${hw.logical_cpus} logical cores` : null,
      hw.gpu === "cuda" ? "NVIDIA card (CUDA)" : "no NVIDIA GPU in use"].filter(Boolean).join(" · "),
    recLines: rec => [
      UI.en.profile[rec.profile],
      "Automatic mode (import, process, review only what needs you)",
      rec.client.cleanStrategy === "joined" ? "Chapter cleaning with joined pages" : "Chapter cleaning one page at a time (less memory)",
      "Offline translation with Argos (model downloaded only after you confirm)",
      `AI models freed from memory after ${Math.round(rec.server.idle_unload_seconds / 60)} min idle`,
    ],
  },
};
