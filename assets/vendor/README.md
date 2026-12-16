# Offline preview assets

The files are unmodified copies from the npm archives below. Verify each archive
against the registry's `dist.integrity` (SHA-512) before copying files. Keep
the adjacent licenses and any whitespace in the generated bundles intact.

| Package | Files from the archive | Archive integrity |
| --- | --- | --- |
| [mermaid 12.4.1](https://registry.npmjs.org/mermaid/-/mermaid-12.4.1.tgz) | `dist/mermaid.min.js` (includes DOMPurify 3.4.17), `LICENSE` | `sha512-8uCLCSeow+N6CrNzAB54lbNFipC1DOPXZeOTeSlfvJaNUohg0A9eebmJNxs4Ik/OyEDqmF2thvyCzkwkmNnTtg==` |
| [katex 0.19.1](https://registry.npmjs.org/katex/-/katex-0.19.1.tgz) | `dist/katex.min.js`, `dist/katex.min.css`, `dist/contrib/auto-render.min.js`, `dist/fonts/`, `LICENSE` | `sha512-jG8uKntjSEcm2EpQOh0XturpPuuC9r3Sq5HLHdsFdWZT27E672SF19QEi+of0/YeOy15lDgRhKvr5614uRrEfA==` |

Copy the contents of each `dist/` subtree into the corresponding package folder
here. Run `tests/test_gui_smoke.py::test_offline_math_and_diagram_render_in_webkit`
after updates to verify the local scripts load with Markveil's content security policy.
