"""Chat providers of the Ask chatbot (P8.3l): one interface, several back ends.

    base.py        Provider, TurnContext, Result; the event vocabulary
    claude_cli.py  `claude -p` on the subscription (P8.3d), the stdlib MCP proxy chat_mcp.py
    anthropic_api.py  the Messages API through the official `anthropic` SDK, streaming tool use
    stubs.py       OpenAI and Gemini: listed, not implemented yet
    tools.py       the seven read-only Biblica tools (tools.json) and their dispatch
    pricing.json   USD per million tokens, with the date the prices were read

chat.py picks the first available provider of the configured order (admin.json) and falls
back to the next one when a provider fails before it has sent any text, or when a paid
provider has reached the daily cap.
"""
