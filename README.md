# Piley2 by herimonster

Piley2 allows you to combine photos, scans and pages from PDFs in one joint PDF document. Drag pages into order, rotate them individually and export to A4 or keep each imported PDF page's original size. Piley2 works completely offline and keeps existing PDF text, vector graphics and embedded images.

**[MIT-licensed code](LICENSE.txt) · [Separate terms for the hedgehog](ARTWORK.txt) · [Third-party notices](notices/THIRD-PARTY.txt)**

![Piley2 showing four sample pages](preview.png)

## How to run

### Windows

#### Binaries

**[Download Piley2 for Windows binary (64-bit)](https://github.com/herimonster/Piley2/releases/download/v1.2.1-rc.2/Piley2-1.2.1-rc.2-Windows-x64.zip)**

1. Extract **Piley2-1.2.1-rc.2-Windows-x64.zip** to a new writable local folder with a short path on Windows 10 22H2 or Windows 11. Leave the entire folder together.
2. Double-click **Piley2.exe**. The first run asks for permission to download about 132 MB to download ImageMagick and Tesseract which are used for image processing and text recognition. 
3. Piley2 starts automatically. The application uses its private copy under `app/runtime` on future launches. No Python installation, administrator rights or continuing internet access are needed. The program does not upload documents or check for updates. Delete the extracted folder to uninstall.

If setup fails, check your connection, available disk space (allow 700 MB during setup), folder permissions and access to python.org, files.pythonhosted.org, GitHub and its file hosts. You can use **Check-Piley2.cmd** to check the installed app, ImageMagick, the OCR models, PDF import and export with temporary samples.

#### Run from source

**[Download Piley2 sources](https://github.com/herimonster/Piley2/releases/download/v1.2.1-rc.2/Piley2-1.2.1-rc.2-Source.zip)**

Use the following commands in the extracted source directory on Windows to run Piley2 fro source

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

For source runs, Piley2 looks for the native executables on PATH and in their usual Windows installation locations. The environment variables `PILEY2_MAGICK` and `PILEY2_TESSERACT` can specify full executable paths. The configured Windows app always uses its private runtime.

#### Build from source

On Windows with Python 3.13 and the Python launcher, run **build-windows.cmd**.

The build produces the Windows setup ZIP, source ZIP and SHA-256 list under `dist`. It compiles the Unicode launcher with Zig 0.14.1. The packaging step verifies mandatory licenses, versions and launcher imports. 

### Linux

#### Run from source

**[Download Piley2 sources](https://github.com/herimonster/Piley2/releases/download/v1.2.1-rc.2/Piley2-1.2.1-rc.2-Source.zip)**

Piley2 uses 64-bit Python 3.11–3.13, ImageMagick 7 and Tesseract 5 for OCR. The source archive includes the English and German models along with the PDF font.

Keep the entire source folder together, including `tools/tesseract/tessdata`. Install ImageMagick 7 (`magick`) and Tesseract 5 (`tesseract`) for your distribution. The source archive includes their required OCR data. In the extracted source directory, run

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python main.py
```

When upgrading an existing virtual environment, run `.venv/bin/python -m pip install -r requirements.txt` again to install the dependencies.

#### Build from source

On Linux, create a build environment with Python 3.11–3.13, then run

```sh
python -m pip install -r build_tools/requirements.txt
python build_tools/portable.py
```

### Tests

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe main.py --self-test
```

The test suite uses Qt's offscreen platform by default. The self-test exercises German and mixed English/German OCR, an image-only export, and a mixed export that reuses the original searchable PDF pages. Set `QT_QPA_PLATFORM=offscreen` for the self-test on a headless Linux machine. Integration cases exercise the native tools, including real text recognition. Missing optional tools cause the relevant integration cases to skip.


## Usage

1. Choose **Add files** or drop files into the window. Every PDF page appears separately, with the original page number under the filename. A photo between two PDFs stays between the two groups of pages.
2. Drag pages into position. The teal line marks the destination. Select a page and use the arrows to rotate it in 90° steps. Use **Remove** to leave that page out. You can import the same file more than once and edit each copy independently.
3. Choose **Portrait**, **Landscape** or **Auto** for A4 pages. Auto chooses an orientation per page after rotation. **Fit** centers the whole page, adding white margins when needed. **Fill** fills the sheet and crops around the center. Zoom and pan affect only the preview.
4. To keep PDF pages at their original sizes, enable **Keep PDF page sizes**. This applies to every PDF page in the list. Select an image to adjust its A4 layout, brightness and contrast, compression and OCR. **Reset** clears the selected page's rotation and image adjustments.
5. On a PDF page, use **View PDF text** to inspect and copy existing text. For an image, **Read page text** runs OCR on demand. **Searchable PDF** enables automatic recognition on all images during export.
6. Choose **Export PDF** and save to a new filename. Keep the sources in place until export finishes. Piley2 protects the files in the list from being overwritten. Click **Open PDF** in the bottom bar to check the result.

### What happens to an imported PDF

PDFium renders thumbnails and screen previews. During export, pypdf reads the original pages, including fonts, vector drawing instructions, embedded photos and existing OCR layers. A4 fitting uses PDF transformations. It does not convert the page into a screenshot. ImageMagick, compression settings and Tesseract apply only to separate image files. A scanned PDF without a text layer stays that way.

Use an unencrypted copy of each PDF. The output is a new document. Bookmarks, links, interactive forms, annotations and digital signatures may be lost or behave differently. Check the result before sharing. Cropping a PDF changes what is visible. Content beyond the visible edges may still be present and searchable. Use a dedicated redaction tool for sensitive material.

Piley2 accepts JPG, JPEG, JFIF, PNG, GIF, BMP, TIFF, WebP, HEIC, HEIF and AVIF images. Codec support depends on the ImageMagick build. Only the first frame of an animated or multipage image is imported. EXIF orientation is applied before manual edits and transparent areas become white.

### Compression

With compression off, Piley2 embeds the full visible image with lossless compression after conversion to 8-bit RGB. This can produce a larger file than the source JPEGs. With compression on, images are downsampled only if needed. Piley2 compares a PNG with a JPEG at the target dimensions and keeps the smaller one. JPEG quality percentages are encoder settings. File size depends on the image.

| Preset | Resolution cap | JPEG quality |
| --- | ---: | ---: |
| Small | 120 dpi | 74% |
| Balanced | 200 dpi | 84% |
| High quality | 300 dpi | 91% |

OCR reads the visible, adjusted pixels before any JPEG compression or downsampling. It can misread handwriting, decorative images, tilted scans and faint type. Rotate pages upright and select the correct language. The PDF contains an aligned, selectable text layer. It does not contain an editable document layout.

### Keyboard shortcuts

| Action | Key |
| --- | --- |
| Add files | Ctrl+O |
| Export PDF | Ctrl+S |
| Move selected page | Ctrl+Up or Ctrl+Down |
| Rotate right or left | Ctrl+R or Ctrl+Shift+R |
| Remove selected page | Delete |
| Undo or redo a page edit | Ctrl+Z or Ctrl+Y |
| Fit preview to window | Ctrl+0 |
| Help | F1 |

### Add an OCR language

Place a trusted Tesseract 5 language model such as `fra.traineddata` in `app/runtime/tools/tesseract/tessdata` in the extracted Windows folder or `tools/tesseract/tessdata` in the source folder. Restart the app. Models are available from [tessdata_fast](https://github.com/tesseract-ocr/tessdata_fast). Use the same model family for combined languages. The build includes English, German and a combined English + German choice.


## Licensing and credits

**Code © 2026 herimonster.** The original Piley2 code, launcher, build scripts, tests and documentation text are available under the [MIT License](LICENSE.txt). Include the copyright and permission notice in copies or substantial portions of the software.

**The hedgehog is excluded from MIT.** The [artwork terms in English and German](ARTWORK.txt) allow sharing complete, unchanged releases, making source forks for development, running local builds and showing Piley2 in reviews and documentation. Please get permission from herimonster before reusing or adapting the hedgehog.

For a modified release without that permission, provide your own `mark.png`, `piley2.ico` and `busy.gif` in `piley2/assets/`. Replace `preview.png` and `preview-de.png` with screenshots of your version. Rebuild the Windows launcher to replace its embedded icon. Keep the original MIT and applicable third-party notices with your release.

Piley2 is based on the original Piley and its hedgehog. ChatGPT (OpenAI) helped write code, run tests and adapt the artwork.

### Third-party software and data

**Qt, PySide6 and Shiboken are used under the GNU LGPL version 3.** You may replace the libraries with compatible modified versions and reverse engineer Piley2 to debug your modifications. See [source archives and replacement instructions](notices/Qt-SOURCE.txt), [LGPL](notices/LGPL-3), [GPL](notices/GPL-3), [Qt component notices](notices/Qt-6.9.3.txt) and [the third-party inventory](notices/THIRD-PARTY.txt). Press F1 to view credits and licenses locally. Third-party software, fonts and language models retain their own licenses.


## Source map

| File | Purpose |
| --- | --- |
| `main.py` | Runtime setup and application entry point |
| `piley2/startup.py` | Portable DLL search paths and startup diagnostics |
| `piley2/window.py` | Controls, history, file dialogs and batch operations |
| `piley2/about.py` | Bilingual help, project credits and local license viewer |
| `piley2/widgets.py` | Page list, drag handling, page preview, progress and animation |
| `piley2/engine.py` | Page model, geometry, ImageMagick, OCR and cancellation |
| `piley2/pdf.py` | Mixed page assembly, image embedding, OCR alignment and atomic output |
| `piley2/pdfpages.py` | PDF import, PDFium previews, existing text and PDF page placement |
| `piley2/workers.py` | Background work and preview coordination |
| `piley2/selftest.py` | Portable diagnostics |
| `piley2/i18n.py`, `piley2/de.json` | Operating system language, Qt translations and German messages |
| `tools/tesseract/tessdata/` | English and German models and searchable PDF font for source runs |
| `piley2/assets/` | Icons, stylesheet and replaceable GIF |
| `build_tools/` | Portable packaging, launcher and pinned dependencies |
| `notices/` | License texts, source locations and dependency notices |


