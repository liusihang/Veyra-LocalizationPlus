# GameSub HUD fonts

- `SourceHanSansSC-Regular.otf` and `SourceHanSansSC-Medium.otf`: unmodified
  Simplified Chinese Regular (400) and Medium (500) from the
  `OTF/SimplifiedChinese/` directory of [Adobe Source Han Sans 2.005R](https://github.com/adobe-fonts/source-han-sans/releases/tag/2.005R).
  See `OFL-SourceHanSans.txt`.
- `RobotoCondensed-Regular.ttf`, `RobotoCondensed-Italic.ttf` and
  `RobotoCondensed-Medium.ttf`: unmodified hinted static Regular (400),
  Regular Italic (400) and Medium (500) from the `Roboto_v3.008/hinted/static/`
  directory of [Roboto v3.008](https://github.com/googlefonts/roboto-3-classic/releases/tag/v3.008).
  See `OFL-RobotoCondensed.txt`
  (from the [Google Fonts distribution](https://github.com/google/fonts/blob/69d0549e8fc7ad72e1531734c81237be401ec4fd/ofl/robotocondensed/OFL.txt)).
- `SUIT-Regular.ttf`, `SUIT-Medium.ttf` and `SUIT-Bold.ttf`: unmodified static
  Regular (400), Medium (500) and Bold (700) from `fonts/static/ttf/` of
  [SUIT 2.0.5](https://github.com/sun-typeface/SUIT) (npm `@sun-typeface/suit@2.0.5`).
  Used only when the HUD or subtitle text is Korean. See `OFL-SUIT.txt`.

All fonts use the SIL Open Font License 1.1. Keep the license files with the
fonts in the independent `GameSub/ui` package. The player does not install them
as system fonts.
