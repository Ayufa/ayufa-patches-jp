# Piko upstream base

This source snapshot follows the stable `main` branch of [crimera/piko](https://github.com/crimera/piko). Upstream files are kept as-is except the Japanese NewX settings resource, which preserves existing Japanese wording and fills new keys from upstream Japanese where available.

- branch: main
- version: 3.12.0
- commit: 969c49f4e2b5d5e78e5ff8cf449299c40b620652
- commit-date: 2026-12-06
- previous-base: 25743f5205937a8f8892994958e02ec7eab83e00
- localized-file: patches/src/main/resources/addresources/values-ja-rJP/newx/strings.xml
- build-scope: NewX patches only; non-NewX modules are removed only in the temporary build tree
