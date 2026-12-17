# Vendored libraries

The page loads no code, styles or fonts from outside servers. The copies live here. The files are kept exactly as downloaded, do not edit them.

Downloaded on `2026-12-15`.

## Leaflet

- **Version**: `1.9.4`
- **Folder**: `leaflet/`
- **Files**: `leaflet.min.js`, `leaflet.min.css`, `images/` (5 png files), `LICENSE`
- **Downloaded from**: `https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/`
- **LICENSE from**: `https://cdn.jsdelivr.net/npm/leaflet@1.9.4/LICENSE`, cdnjs does not carry it
- **License**: BSD 2-Clause

To update:

1. Pick the new version on cdnjs.
2. Replace `leaflet.min.js`, `leaflet.min.css` and the 5 files in `images/`. Keep `images/` next to the css.
3. Replace `LICENSE` from the npm package of the same version.
4. Compare the sha512 of the js and the css with `https://api.cdnjs.com/libraries/leaflet/<version>?fields=sri`.
5. Change the version in this file.

## Font Awesome Free

- **Version**: `6.5.2`
- **Folder**: `fontawesome/`
- **Files**: `css/all.min.css`, `webfonts/` (4 woff2 files: solid, regular, brands, v4compatibility), `LICENSE`
- **Downloaded from**: `https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.5.2/`
- **LICENSE from**: `https://cdn.jsdelivr.net/npm/@fortawesome/fontawesome-free@6.5.2/LICENSE.txt`, cdnjs does not carry it
- **License**: icons CC BY 4.0, fonts SIL OFL 1.1, code MIT
- **Left out**: the 4 ttf fallbacks the css also lists. Every browser that runs this page takes the woff2.

To update:

1. Pick the new version on cdnjs.
2. Replace `css/all.min.css` and the 4 woff2 files in `webfonts/`. Keep `css/` next to `webfonts/`.
3. Replace `LICENSE` from the npm package of the same version.
4. Compare the sha512 of the css with `https://api.cdnjs.com/libraries/font-awesome/<version>?fields=sri`.
5. Change the version in this file.

The icon names the page uses are listed in one place, `ICONS` at the top of [app.js](../app.js).

## Pixelarticons

- **Version**: `2.4.2`
- **Folder**: `pixelarticons/`
- **Files**: `images.svg` (the one icon we use), `LICENSE`
- **Downloaded from**: `https://cdn.jsdelivr.net/npm/pixelarticons@2.4.2/`
- **License**: MIT, by Gerrit Halfmann
- **Used for**: the site icon in the browser tab. The files the page links are made from it and live one folder up: [favicon.svg](../favicon.svg), [favicon.ico](../favicon.ico), [apple-touch-icon.png](../apple-touch-icon.png).

What the three files are:

- `favicon.svg`: the icon's path with two colours. Dark ink (`#151515`) on a light tab bar, light ink (`#d6d6d6`) on a dark one, switched by `prefers-color-scheme` inside the file.
- `favicon.ico`: 16, 32 and 48 px in a middle grey (`#878787`) that shows on both, for browsers that do not take the svg.
- `apple-touch-icon.png`: 180 px, light ink on the page's dark background, for a phone's home screen.

To change the icon:

1. Download the new svg from the same package into `pixelarticons/`.
2. Put its `<path>` into `favicon.svg` in place of the old one.
3. Draw `favicon.ico` and `apple-touch-icon.png` again from it, on the icon's 24 unit grid.
4. Change the file name and version in this file.

## IBM Plex Mono

- **Version**: `@fontsource/ibm-plex-mono` `5.3.2`, the version jsDelivr gave for `@5` on the download day
- **Folder**: `ibm-plex-mono/`
- **Files**: `400.css`, `files/` (6 woff2 files, weight 400 normal: latin, latin-ext, cyrillic, cyrillic-ext, vietnamese, symbols2), `LICENSE`
- **Downloaded from**: `https://cdn.jsdelivr.net/npm/@fontsource/ibm-plex-mono@5.3.2/`
- **License**: SIL OFL 1.1
- **Left out**: the 6 woff fallbacks the css also lists. Every browser that runs this page takes the woff2.

To update:

1. Ask `https://data.jsdelivr.com/v1/packages/npm/@fontsource/ibm-plex-mono/resolved?specifier=5` for the newest version.
2. Replace `400.css`, `LICENSE` and every woff2 file that `400.css` lists, into `files/`.
3. Change the version in this file.
