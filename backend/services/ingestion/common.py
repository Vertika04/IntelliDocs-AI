from __future__ import annotations

from dataclasses import dataclass, field


class IngestionError(Exception):
    """A problem with the user's file / URL. The message is shown to the user as-is."""


@dataclass
class Extracted:
    title: str
    segments: list[dict]            # [{"label": "p.3", "text": "..."}]
    content_type: str               # pdf | docx | txt | pptx | web | youtube | text
    page_count: int = 0
    ocr_used: bool = False
    notes: list[str] = field(default_factory=list)

    @property
    def char_count(self) -> int:
        return sum(len(s["text"]) for s in self.segments)
