"""Render a selected quote and its provenance as portable Markdown."""

from dataclasses import dataclass
from pathlib import Path
import re
from uuid import UUID


@dataclass(frozen=True)
class Excerpt:
    quote: str
    source_label: str
    source_path: str | None = None
    source_note_id: str | None = None
    start_line: int | None = None
    end_line: int | None = None
    heading: str | None = None
    observation: str = ""

    def markdown(self, *, new_note: bool = False) -> str:
        label = _label(self.source_label) or "Untitled"
        if self.source_note_id:
            note_id = UUID(self.source_note_id)
            source = f"[{label}](#markveil-note-{note_id}) (`{note_id}`)"
        elif self.source_path:
            uri = Path(self.source_path).as_uri()
            if self.start_line is not None:
                uri += f"#L{self.start_line}"
                if self.end_line is not None and self.end_line != self.start_line:
                    uri += f"-L{self.end_line}"
            source = f"[{label}]({uri})"
        else:
            source = label
        if self.heading:
            source += f" · {_label(self.heading)}"
        if self.start_line is not None:
            start, end = self.start_line, self.end_line
            source += f" · lines {start}–{end}" if end is not None and start != end else f" · line {start}"

        longest = max((len(match.group()) for match in re.finditer(r"`+", self.quote)), default=0)
        fence = "`" * max(3, longest + 1)
        last_break = "" if self.quote.endswith("\n") else "\n"
        title = f"# Excerpt from {label}" if new_note else "### Excerpt"
        block = f"{title}\n\nSource: {source}\n\n{fence}\n{self.quote}{last_break}{fence}\n"
        if self.observation:
            block += f"\n**Observation**\n\n{self.observation}"
        return block


def _label(text: str) -> str:
    return re.sub(r"([\\`*_{}\[\]<>!&])", r"\\\1", " ".join(text.splitlines())).strip()
