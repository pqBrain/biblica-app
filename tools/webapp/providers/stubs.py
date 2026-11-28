"""Providers `openai` and `gemini`: listed in the admin page, not implemented yet (P8.3l).

They keep the interface so a later item only fills run() and test(); until then they are never
available, so the order skips them.
"""
from __future__ import annotations

from providers.base import Provider, Result, TurnContext


class Stub(Provider):
    paid = True

    def __init__(self, name: str, label: str):
        self.name, self.label = name, label

    def available(self, cfg: dict) -> tuple[bool, str]:
        return False, f"{self.label} is not implemented yet"

    def run(self, ctx: TurnContext, cfg: dict) -> Result:
        return Result(error="unavailable", message=f"{self.label} is not implemented yet")

    def test(self, cfg: dict) -> dict:
        return {"ok": False, "error": f"{self.label} is not implemented yet"}


def openai() -> Stub:
    return Stub("openai", "OpenAI")


def gemini() -> Stub:
    return Stub("gemini", "Gemini")
