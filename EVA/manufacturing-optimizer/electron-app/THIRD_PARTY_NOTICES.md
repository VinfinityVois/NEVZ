# Third-party notices

## Fontsource font packages

The Electron renderer self-hosts the following typefaces through npm packages:

| Package | Version | Typeface | License |
|---|---:|---|---|
| @fontsource/inter | 5.3.2 | Inter | SIL Open Font License 1.1 |
| @fontsource/manrope | 5.3.2 | Manrope | SIL Open Font License 1.1 |
| @fontsource/jetbrains-mono | 5.3.1 | JetBrains Mono | SIL Open Font License 1.1 |

The package-provided font files and license notices are installed under `node_modules`.
The renderer loads CSS and WOFF2 assets from the local application package; it does not
request fonts from Google Fonts or a third-party CDN at runtime.

Project sources:
- Inter: https://github.com/rsms/inter
- Manrope: https://github.com/googlefonts/manrope
- JetBrains Mono: https://github.com/JetBrains/JetBrainsMono
