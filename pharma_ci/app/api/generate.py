"""Generic text-generation endpoint for the interactive UI features.

The Summarize hub, the humanizer and the document Q&A used to call the LLM
provider directly from the browser with a baked-in API key. That exposed the
key to every user. Instead they now POST the prompt here and the server runs it
with the admin-configured model + server-side key (the ``alert`` profile in
``app.llm``). This is why members can use these features but can't change the
model — the model is server config, never client-controlled.

Authenticated users only; no special permission (running a summary is a normal
member action). Degrades gracefully when no model is configured (see run_template).
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.dependencies import get_current_user, require_section
from app.llm import run_template
from app.models.user import User

# Serves the Summarize hub only (src/services/gemini.ts -> summarizeNews /
# generateHumanizedVersion / chatWithDocument, all rendered inside App.tsx's Analysis Hub).
# `view.summarize` had no backend enforcement, so a member restricted away from Summarize
# could still POST an arbitrary prompt here and spend on the firm's model.
router = APIRouter(tags=["generate"], dependencies=[Depends(require_section("summarize"))])


class GenerateRequest(BaseModel):
    system: str
    user: str


class GenerateResponse(BaseModel):
    content: str
    model: str


@router.post("/generate", response_model=GenerateResponse)
def generate(
    payload: GenerateRequest,
    _user: User = Depends(get_current_user),
) -> GenerateResponse:
    """Run one chat completion (system + user) on the server-side alert model."""
    result = run_template(payload.system, payload.user)
    return GenerateResponse(content=result["content"], model=result["model"])
