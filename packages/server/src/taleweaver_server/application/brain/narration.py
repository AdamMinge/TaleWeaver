"""The narrator's markup: `@Speaker: words` for dialogue, and suggested next moves after
a `[[suggestions]]` line. Parsed into story blocks; filtered for the live stream."""

import re
from collections.abc import Iterable

from taleweaver_engine.character import CharacterSheet

from taleweaver_server.domain.models import NewBlock
from taleweaver_server.domain.world import ARTICLES, Entity, EntityKind, SecretNames

SUGGESTIONS_MARK = "[[suggestions]]"
MAX_SUGGESTIONS = 3
MAX_SUGGESTION_CHARS = 80
_DIALOGUE = re.compile(r"^@([^:\n]{1,40}):\s*(.+)$")
_SUGGESTION = re.compile(r"^\s*(?:[-*]|\d+[.)])\s*(.+)$")
_PARAGRAPHS = re.compile(r"\n\s*\n")
CONTEXT = 8  # characters of what was shown kept as context for the next chunk


def parse_narration(text: str) -> tuple[list[NewBlock], list[str]]:
    """Story blocks (narration paragraphs and dialogue lines) and the suggestions."""
    story, marked, tail = text.partition(SUGGESTIONS_MARK)
    blocks: list[NewBlock] = []
    for paragraph in _PARAGRAPHS.split(story):
        prose: list[str] = []
        for raw in paragraph.splitlines():
            line = raw.strip()
            spoken = _DIALOGUE.match(line)
            if spoken:
                if prose:
                    blocks.append(NewBlock(kind="narration", text=" ".join(prose)))
                    prose = []
                speaker, words = spoken.group(1).strip(), spoken.group(2).strip()
                blocks.append(NewBlock(kind="dialogue", text=words, speaker=speaker))
            elif line.lstrip("@").strip():
                prose.append(line.lstrip("@").strip())
        if prose:
            blocks.append(NewBlock(kind="narration", text=" ".join(prose)))
    suggestions: list[str] = []
    for line in tail.splitlines() if marked else []:
        found = _SUGGESTION.match(line)
        if found and len(suggestions) < MAX_SUGGESTIONS:
            suggestions.append(found.group(1).strip()[:MAX_SUGGESTION_CHARS])
    return blocks, suggestions


def _words(name: str) -> tuple[str, ...]:
    """A name's words, folded, without a leading article ("the Ferryman" -> ("ferryman",))."""
    words = re.findall(r"[\w'-]+", name.casefold())
    return tuple(words[1:] if len(words) > 1 and words[0] in ARTICLES else words)


def name_speakers(
    blocks: Iterable[NewBlock], party: Iterable[CharacterSheet], entities: Iterable[Entity]
) -> list[NewBlock]:
    """Dialogue blocks with whose portrait goes beside them: a party member, or a person the
    party knows of, by their whole name or by words of it that fit no one else."""
    members = {s.id: _words(s.name) for s in party}
    known = {f"member/{id}": words for id, words in members.items()}
    for e in entities:
        if e.kind == EntityKind.PERSON and not e.secret and e.id not in members:
            known[f"entity/{e.id}"] = _words(e.name)

    def ref(speaker: str) -> str | None:
        said = _words(speaker)
        if not said:
            return None
        exact = [r for r, words in known.items() if words == said]
        if exact:
            return exact[0]
        partly = [r for r, words in known.items() if set(said) <= set(words)]
        return partly[0] if len(partly) == 1 else None

    return [
        b.model_copy(update={"speaker_ref": ref(b.speaker)})
        if b.kind == "dialogue" and b.speaker
        else b
        for b in blocks
    ]


class LiveFilter:
    """What to show while the narration streams: everything before the suggestions mark,
    with dialogue markers dropped and secret names taken out. A tail that might be the
    start of the mark or of a secret name is held back until the next chunk shows what
    it is."""

    def __init__(self, secrets: SecretNames | None = None) -> None:
        self._secrets = secrets or SecretNames(())
        self._pending = ""
        self._shown = ""  # the last few characters let through (for redaction's context)
        self._done = False
        self._line_start = True

    def feed(self, chunk: str) -> str:
        if self._done:
            return ""
        self._pending += chunk
        at = self._pending.find(SUGGESTIONS_MARK)
        if at >= 0:
            shown, self._pending, self._done = self._pending[:at], "", True
            return self._clean(shown)
        hold = next(
            (
                n
                for n in range(min(len(SUGGESTIONS_MARK) - 1, len(self._pending)), 0, -1)
                if SUGGESTIONS_MARK.startswith(self._pending[-n:])
            ),
            0,
        )
        hold = max(hold, self._secrets.held(self._pending))
        cut = len(self._pending) - hold
        shown, self._pending = self._pending[:cut], self._pending[cut:]
        return self._clean(shown)

    def flush(self) -> str:
        shown, self._pending = ("" if self._done else self._pending), ""
        return self._clean(shown)

    def _clean(self, text: str) -> str:
        out: list[str] = []
        for ch in self._secrets.redact(text, self._shown):
            if ch == "@" and self._line_start:
                self._line_start = False
                continue
            out.append(ch)
            self._line_start = ch == "\n"
        self._shown = (self._shown + text)[-CONTEXT:]
        return "".join(out)
