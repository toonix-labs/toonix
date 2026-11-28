# Model attributions

## Comic text and speech-bubble detector

- Model: [comic-text-and-bubble-detector](https://huggingface.co/ogkalu/comic-text-and-bubble-detector)
- Author: ogkalu
- License: Apache License 2.0
- Runtime file: `models/comic_bubble_detector.onnx` (downloaded on first automatic cleanup; not bundled)
- Classes: `bubble`, `text_bubble`, and `text_free`; Toonix cleans only `text_bubble` detections.
- The model page describes training on approximately 11,000 comic, manga, and webtoon images. Training data is not redistributed by Toonix.

Toonix verifies the downloaded ONNX file against SHA-256
`5fe9e4f576e49d4e7e8b0e029d6d3cdc252abd4694113e1cae120e62c931ea79` before loading it.

## LaMa inpainting

- Model: [Carve/LaMa-ONNX](https://huggingface.co/Carve/LaMa-ONNX) (`lama_fp32.onnx`), an ONNX export of
  [LaMa](https://github.com/advimman/lama) (Suvorov et al., "Resolution-robust Large Mask Inpainting with Fourier Convolutions").
- License: Apache License 2.0
- Runtime file: `models/lama_fp32.onnx` (208 MB, downloaded by the setup/start scripts; not bundled)
- Toonix verifies the download against SHA-256
  `1faef5301d78db7dda502fe59966957ec4b79dd64e16f03ed96913c7a4eb68d6` before using it.


## Fonts for translated text

Bundled in `client/fonts/` (from the Google Fonts repository), free to redistribute:

| Font | Use in Toonix | License |
| --- | --- | --- |
| Comic Neue (Craig Rozynski) | dialogue (default) | SIL OFL 1.1 (`OFL-ComicNeue.txt`) |
| Patrick Hand (Patrick Wagesreiter) | handwritten dialogue | SIL OFL 1.1 (`OFL-patrickhand.txt`) |
| Kalam (Indian Type Foundry) | thoughts / narration | SIL OFL 1.1 (`OFL-kalam.txt`) |
| Gochi Hand (Huerta Tipográfica) | whispers / asides | SIL OFL 1.1 (`OFL-gochihand.txt`) |
| Bangers (Vernon Adams) | shouts / SFX | SIL OFL 1.1 (`OFL-Bangers.txt`) |
| Bubblegum Sans (Angel Koziupa) | light SFX | SIL OFL 1.1 (`OFL-bubblegumsans.txt`) |
| Luckiest Guy (Astigmatic) | titles / SFX | Apache 2.0 (`LICENSE-Apache-2.0.txt`) |
| Permanent Marker (Font Diner) | signs / notes | Apache 2.0 (`LICENSE-Apache-2.0.txt`) |

Popular scanlation fonts (CC Wild Words, Anime Ace, etc.) are commercial or free for personal use only, so they
are not shipped. Use **+ Font** in the translation editor to import your own `.ttf/.otf/.woff`; it is stored
only in your browser (IndexedDB).

## Reference project

The chapter tools (strip export, flat paint brush, lasso, redo, translation scripts) were inspired by
[Manga Cleaner Studio](https://github.com/NeTRuNNeRGLiTCH/manga-cleaner) (Apache-2.0). No code was copied;
its script format (`<translation>`, `Image N [file]`, `-` lines, `//` line breaks) is supported for compatibility.

## Offline translation models (downloaded only when you confirm, see `docs/translation.md`)

| Model | Source | License |
|---|---|---|
| Argos Translate en→pb 1.9 | OPUS-MT (Tiedemann & Thottingal), packaged by Argos Translate | CC-BY 4.0 |
| OPUS-MT en-ROMANCE, CTranslate2 int8 | Helsinki-NLP/opus-mt-en-ROMANCE, conversion `manancode/opus-mt-en-ROMANCE-ctranslate2-android` | CC-BY 4.0 (original) |
| OPUS-MT tc-big en-pt, CTranslate2 int8 | Helsinki-NLP/opus-mt-tc-big-en-pt, conversion `gow-solucoes/opus-mt-en-pt-ct2` | CC-BY 4.0 |

Attribution: Tiedemann, J. and Thottingal, S. (2020). OPUS-MT — Building open translation services for the World. EAMT 2020.
The conversions are pinned to a commit and every file is checked by SHA-256 before it is installed.
