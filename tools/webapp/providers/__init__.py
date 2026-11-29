"""Chat providers of the Ask chatbot (P8.3l): one interface, several back ends.

    base.py        Provider, TurnContext, Result; the event vocabulary
    claude_cli.py  `claude -p` on the subscription (P8.3d), the stdlib MCP proxy chat_mcp.py
    anthropic_api.py  the Messages API through the official `anthropic` SDK, streaming tool use
    openai_api.py  OpenAI (Responses API) and any OpenAI-compatible server (Chat Completions), P8.3p
    gemini_api.py  Gemini (generateContent, streamed), P8.3p
    http.py        stdlib HTTPS + SSE transport and error classes of the two above (no SDK)
    loop.py        the tool runner, text output and history shared by the HTTP providers
    tools.py       the seven read-only Biblica tools (tools.json) and their dispatch
    pricing.json   USD per million tokens, with the date the prices were read

chat.py picks the first available provider of the configured order (admin.json) and falls
back to the next one when a provider fails before it has sent any text, or when a paid
provider has reached the daily cap.
"""
