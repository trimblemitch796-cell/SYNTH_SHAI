"""The one shared SHAI default persona prompt (SHAI_PERSONA.txt) for every Python build.

The Android app reads the very same file through a build-time asset copy (see ShaiPersona.kt).
Rendering rules (identical in Kotlin and Python):
  * lines starting with "#" and blank lines are dropped;
  * "[offline] " lines are kept only when online=False, "[online] " lines only when online=True (tag removed);
  * every other line is kept; lines that are blank after the tag is removed are dropped;
  * kept lines are joined with a newline, and the result must not be blank.
"""
from pathlib import Path

PERSONA_FILE = Path(__file__).with_name("SHAI_PERSONA.txt")
OFFLINE_TAG = "[offline] "
ONLINE_TAG = "[online] "


def render(raw: str, online: bool = False) -> str:
    """Render raw persona text for an on-device (online=False) or hosted (online=True) build."""
    kept = []
    for line in raw.replace("\r\n", "\n").split("\n"):
        if not line.strip() or line.startswith("#"):
            continue
        if line.startswith(OFFLINE_TAG):
            if not online:
                kept.append(line[len(OFFLINE_TAG):])
        elif line.startswith(ONLINE_TAG):
            if online:
                kept.append(line[len(ONLINE_TAG):])
        else:
            kept.append(line)
    kept = [line for line in kept if line.strip()]  # a tag followed only by spaces is not content
    text = "\n".join(kept)
    if not text.strip():
        raise ValueError("SHAI persona is empty")
    if "<|" in text:
        raise ValueError("SHAI persona may not contain chat-template markers")
    return text


def load(online: bool = False) -> str:
    """The rendered persona. Fails loudly if the shared file is missing or unreadable."""
    return render(PERSONA_FILE.read_text(encoding="utf-8"), online=online)
