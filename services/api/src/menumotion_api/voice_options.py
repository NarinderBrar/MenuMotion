"""Supported local narration voices and the author's intake choice."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, model_validator

VOICES = {
    "af_heart": "Heart (female, US)",
    "af_bella": "Bella (female, US)",
    "am_michael": "Michael (male, US)",
    "am_adam": "Adam (male, US)",
    "bf_emma": "Emma (female, UK)",
    "bm_george": "George (male, UK)",
}


class NarrationChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["ai", "uploaded", "silent"] = "ai"
    voice: str = "af_heart"

    @model_validator(mode="after")
    def supported_voice(self) -> "NarrationChoice":
        if self.voice not in VOICES:
            raise ValueError("Choose one of the listed voices")
        return self
