# Third-party material

## Provider marks (model menus, model picker)

File: `frontend/src/lib/providerIcons.js`

| Mark | Source | Licence |
|---|---|---|
| Google Gemini, Anthropic, OpenRouter, Mistral AI, DeepSeek, Ollama, Meta, Perplexity, Hugging Face, NVIDIA, Qwen | [Simple Icons](https://simpleicons.org) 16.40.0 (`simple-icons` on npm), SVG path and brand hex copied unchanged | CC0-1.0 (package licence; none of these entries carries a per-icon licence override in `data/simple-icons.json`) |

Notes

- Shapes are not modified. Colours are the Simple Icons brand hex, except marks whose brand colour is black
  or near-black (Anthropic `#191919`, Ollama `#000000`): those are drawn in the current text colour so they stay
  visible on the dark theme.
- Simple Icons lists brand guidelines for Hugging Face (https://huggingface.co/brand) and Meta
  (https://www.facebook.com/brand/resources/meta/company-brand).
- The names and marks are trademarks of their owners; they are used only to say which company's model is
  called. CC0 covers the icon files, not the trademarks.
- OpenAI, Groq, xAI, Cohere, Cerebras, Together, Fireworks, Moonshot, Microsoft, Amazon and Z.ai are **not** in
  Simple Icons 16.40.0 and no logo of theirs is bundled. They are shown as a plain letter tile drawn in
  `ProviderIcon.vue`. Unknown providers get a neutral chip glyph, also drawn there.
- No code, image or logo from poe.com is used. The picker layout was written for this repository.
