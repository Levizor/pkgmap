# Changelog

## [0.6.0](https://github.com/Levizor/pkgmap/compare/v0.5.1...v0.6.0) (2026-12-28)


### Features

* add stale DB refresh check and thread variant through resolver ([142f75b](https://github.com/Levizor/pkgmap/commit/142f75b33117a16276eec85e77dcb9a45b0db648))
* add stale DB refresh check and thread variant through resolver ([adc425a](https://github.com/Levizor/pkgmap/commit/adc425a55816b9b116c09d4426458cb408286404))
* **flathub:** disambiguate shared-URL matches by exact name or app-id tail ([02bbeab](https://github.com/Levizor/pkgmap/commit/02bbeabd872bb7cf994bcfa078eaad9a6da105c7))
* **flathub:** index Flathub desktop apps via AppStream URL matching ([b56189b](https://github.com/Levizor/pkgmap/commit/b56189ba0604547af7731ec9743592b67836ccb3))
* **flathub:** index Flathub desktop apps via AppStream URL matching ([bd71f8f](https://github.com/Levizor/pkgmap/commit/bd71f8faed7602b9e5f161b185de0ff4d442ee4a))


### Documentation

* note Flathub AppStream source in README and GEMINI.md ([f9d558f](https://github.com/Levizor/pkgmap/commit/f9d558fea1fd443877e9a6421b5d70906d370d77))

## [0.5.1](https://github.com/Levizor/pkgmap/compare/v0.5.0...v0.5.1) (2026-12-25)


### Bug Fixes

* **db:** filter latest database release strictly to db-* tags ([5686a88](https://github.com/Levizor/pkgmap/commit/5686a88cf3dcbee717069df0e2fedcb24ffeb783))
* **db:** filter latest database release strictly to db-* tags ([25cb1c2](https://github.com/Levizor/pkgmap/commit/25cb1c2260bd7c9acee7ccde341daac8d192892d))

## [0.5.0](https://github.com/Levizor/pkgmap/compare/v0.4.0...v0.5.0) (2026-12-25)


### Features

* **nix:** normalize versioned interpreter package-set prefixes ([0ac7533](https://github.com/Levizor/pkgmap/commit/0ac75337c37826da988529bb24602760d0daa1d5))
* **nix:** normalize versioned interpreter package-set prefixes ([e4e0671](https://github.com/Levizor/pkgmap/commit/e4e0671f295b74b4d04ebebd77c8c0172e37531c))

## [0.4.0](https://github.com/Levizor/pkgmap/compare/v0.3.0...v0.4.0) (2026-12-22)


### Features

* add project-level PackageCategory metadata ([2db00fc](https://github.com/Levizor/pkgmap/commit/2db00fc8eeb2f7555360b8bcd9573c322e8f1d1e))
* add project-level PackageCategory metadata ([435fb13](https://github.com/Levizor/pkgmap/commit/435fb13b4a8fac11bd82b3d88958ac0913e0eb41))

## [0.3.0](https://github.com/Levizor/pkgmap/compare/v0.2.1...v0.3.0) (2026-11-02)


### Features

* **resolver:** add opt-in suffix fallback for unlisted versioned repositories ([8e7a82f](https://github.com/Levizor/pkgmap/commit/8e7a82f9819924a262afc47beafa60bd4ae37493))
* **resolver:** add opt-in suffix fallback for unlisted versioned repositories ([07106fb](https://github.com/Levizor/pkgmap/commit/07106fbbe54d630090b90f93e5d8455d77233725))

## [0.2.1](https://github.com/Levizor/pkgmap/compare/v0.2.0...v0.2.1) (2026-10-26)


### Bug Fixes

* **core:** export normalize_nix_package_name in library root ([09371af](https://github.com/Levizor/pkgmap/commit/09371af1a119c92347d49dc9f0000fa694974ce1))
* **core:** export normalize_nix_package_name in library root ([934530a](https://github.com/Levizor/pkgmap/commit/934530a0a5dfc76a3acdf8c7cb13e770b0a8c68c))

## [0.2.0](https://github.com/Levizor/pkgmap/compare/v0.1.1...v0.2.0) (2026-10-26)


### Features

* **cli,resolver:** support batch CLI resolution and project fallback ([161facf](https://github.com/Levizor/pkgmap/commit/161facfb4761a9ad87e1268285c62eb3b66833a2))
* **cli,resolver:** support batch CLI resolution and project fallback ([a8861dc](https://github.com/Levizor/pkgmap/commit/a8861dc9a95aa21d42015a3ae758a888d9dd175c))
* **lib,cli:** support core and full database variants ([b7ee619](https://github.com/Levizor/pkgmap/commit/b7ee619b82fa89a6fd6cd2341fc10efab4d6f1dd))
* **lib,cli:** support core and full database variants ([c296c7a](https://github.com/Levizor/pkgmap/commit/c296c7af231ad0ea9787314dc85a39a3764eb56a))
* **pipeline:** add repos.toml and generate pkgmap-core.db release artifact ([6efbb05](https://github.com/Levizor/pkgmap/commit/6efbb051ecf554586126184dd25130f931af6da5))
* **pipeline:** add repos.toml and generate pkgmap-core.db release artifact ([05c964b](https://github.com/Levizor/pkgmap/commit/05c964bf328f773b738774d1ab8a93e310ea5ae1))
* **web:** add mobile card view and responsive touch improvements ([94ed741](https://github.com/Levizor/pkgmap/commit/94ed74119fa3f94089781fb8e525d9facaaca5b3))
* **web:** add mobile card view and responsive touch improvements ([0558dce](https://github.com/Levizor/pkgmap/commit/0558dceb61df6184869f8692531f939ca8df8067))
* **web:** add Repology project links and dedicated batch column ([022a9e7](https://github.com/Levizor/pkgmap/commit/022a9e7edfc43036ce21e70064ce2e9b77c403c5))
* **web:** add Repology project links and row action ([fb75a69](https://github.com/Levizor/pkgmap/commit/fb75a69b41872278ea8ae2d8559dccd8703eafd2))
* **web:** default to core database and add Core/Full DB switcher ([f9d9b75](https://github.com/Levizor/pkgmap/commit/f9d9b75c3c7f5fb4f870e08601f1722d2af9631e))
* **web:** default to core database and add Core/Full DB switcher ([ee8c198](https://github.com/Levizor/pkgmap/commit/ee8c198ae38f3cf650ef74146da977735d0b3586))
* **web:** integrate Repology link as icon action next to copy button ([c6eccfa](https://github.com/Levizor/pkgmap/commit/c6eccfaef06a7dc3251826a796cf7a242e129771))
* **web:** switch to official SQLite3 WASM with streaming OPFS SAHPool ([49afc18](https://github.com/Levizor/pkgmap/commit/49afc181cae76ba6096efe8f4ad6b8ac5f6a89eb))
* **web:** switch to official SQLite3 WASM with streaming OPFS SAHPool ([ba7a23c](https://github.com/Levizor/pkgmap/commit/ba7a23cd789a42cb69828126ede72d14062db181))
* **web:** switch to SVG Repology logo and simplify icon button ([e46f377](https://github.com/Levizor/pkgmap/commit/e46f377c14fd0b5235a89c85aad965ee2cf181f8))


### Bug Fixes

* **resolver,pipeline:** normalize nix unwrapped package names ([de0ed65](https://github.com/Levizor/pkgmap/commit/de0ed65f8215fa83c7d16b854771bae78dffe675))
* **resolver,pipeline:** normalize nix unwrapped package names ([d1bbef1](https://github.com/Levizor/pkgmap/commit/d1bbef19164f1686c261d96692852465cd70ed67))
* **web:** dynamically extract Content-Length header without hardcoded fallbacks ([0354d0b](https://github.com/Levizor/pkgmap/commit/0354d0b0a51df5a7399dbfb907c51b477716dd52))
* **web:** validate projects table presence and update compressed size estimate ([e4e232c](https://github.com/Levizor/pkgmap/commit/e4e232c2a395abad5ef63ba61f339bda861471a1))
* **web:** wire btn-repology-action href in batch rendering ([91834d6](https://github.com/Levizor/pkgmap/commit/91834d60895eb139afa249ecef57ac769750ea06))


### Performance Improvements

* **db:** normalize projects schema to reduce database size ([7541c91](https://github.com/Levizor/pkgmap/commit/7541c9154c6abca1d5887785822e347e168a898c))
* **db:** normalize projects schema to reduce database size ([42fb64d](https://github.com/Levizor/pkgmap/commit/42fb64d653cdd62093f997b1dece836f6aa13180))
