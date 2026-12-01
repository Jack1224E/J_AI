# J_AI / Verity

Verity is a local-first, ChatGPT-style research assistant that sends every
prompt to NVIDIA NIM with a strict verification protocol, live web crawling,
and citations.

- App code and docs: [`chat/`](chat/)
- Setup, features, and deployment: [`chat/README.md`](chat/README.md)
- Original research protocols: [`Researching Protocol/`](Researching%20Protocol/)

Run locally:

```bash
cd chat
python3 server.py
```

Then open <http://127.0.0.1:8000>.
