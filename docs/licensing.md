# Licensing

NeonStarTV combines three kinds of material, each with its own terms.

## Code — MIT

All original source code in this repository (the baker, `serve.py`, the client,
the Makefile and tests) is licensed under the MIT License. See `LICENSE`.
You may use, modify, redistribute and sublicense it, provided the copyright
notice and permission notice are kept.

## Fonts — SIL Open Font License 1.1

Two bundled typefaces are licensed under the SIL Open Font License, Version
1.1 (OFL):

* **Orbitron** — `assets/fonts/orbitron.woff2` (variable, 400–900)
* **Rajdhani** — `assets/fonts/rajdhani-400.woff2`,
  `assets/fonts/rajdhani-600.woff2` and `assets/fonts/rajdhani-700.woff2`

The full licence texts are vendored alongside the fonts as
`assets/fonts/OFL-Orbitron.txt` and `assets/fonts/OFL-Rajdhani.txt`. The OFL
allows the fonts to be used, embedded and redistributed with software, but
they may not be sold on their own, and their licence notices must be retained.
The fonts are not covered by the project's MIT licence.

## Media — rights stay with rights-holders

Video and audio media is **not** part of this project's software licence. It
is streamed from archive.org and remains the property of its respective
rights-holders. NeonStarTV does not host or redistribute it — items are
referenced by identifier and resolved from archive.org at playback time.

Archive.org items are **not uniformly free**. Public-domain items sit
alongside items that are merely publicly *accessible*, and rights vary from
item to item. Do not assume that because an item plays, it may be reused or
redistributed. Where an item's metadata publishes a licence, the baker records
that licence URL per item in the generated files under
`data/details/<channel>/v<N>.json`, in the same order as the manifest's items,
so each item's terms can be inspected.

It is your responsibility to respect the licence and rights terms of every
item you stream, reuse or redistribute, and to comply with archive.org's own
terms of use.
