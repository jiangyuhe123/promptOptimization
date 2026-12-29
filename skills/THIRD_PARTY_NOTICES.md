# Third-Party Notices

The following skill folders were extracted from
[ComfyUI_Qwen_H3_Prompt](https://github.com/chflame163/ComfyUI_Qwen_H3_Prompt)
(MIT License, Copyright (c) 2026 chflame163), which bundles the MiniMax H3
official skills authored by the MiniMax team:

- `3d-animation-short-generator`
- `brand-promo-video-generator`
- `co-op-game-intro-generator`
- `h3-prompt-writing`
- `handdrawn-live-video-generator`
- `minimalist-product-ad-generator`
- `music-video-subtitle-generator`
- `paper-collage-explainer-generator`
- `papercraft-stop-motion-explainer`

Local modifications: bilingual menu metadata (`display_name`,
`description_i18n`) was added to the frontmatter; the 8 style skills were
adapted for chat-only use (no MiniMax Hub tools or media generation — they
output copy-ready prompts and production plans under the `【最终提示词】`
marker); skill-relative `references/...` paths were rewritten to absolute
`/<skill>/references/...` paths for the app's skill filesystem backend.

## MIT License (ComfyUI_Qwen_H3_Prompt)

```
MIT License

Copyright (c) 2026 chflame163

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```