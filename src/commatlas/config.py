"""Configuration: the OpenAlex API key, the User-Agent and the data paths.

The key is read by name only. ``load_api_key`` looks at the ``OPENALEX_API_KEY`` environment
variable first, then at that one line of a KEY=VALUE secrets file. It never loads any other
name from the file, and it never prints, logs or returns anything but the key's value.
"""

from __future__ import annotations

import os
import stat
import sys
from dataclasses import dataclass
from pathlib import Path

import pyalex
import requests

from commatlas import __version__

KEY_NAME = "OPENALEX_API_KEY"
#: Overrides the secrets file location.
SECRETS_FILE_ENV = "COMMATLAS_SECRETS_FILE"
DEFAULT_SECRETS_FILE = Path("~/.config/kraishan/secrets.env")
#: Optional contact appended to the User-Agent, for example a project URL. Not set by default.
CONTACT_ENV = "COMMATLAS_CONTACT"
#: Overrides the data directory (default: ./data).
DATA_DIR_ENV = "COMMATLAS_DATA_DIR"

API_BASE = "https://api.openalex.org"


class MissingKeyError(RuntimeError):
    """The OpenAlex API key is not configured."""


def _secrets_file() -> Path:
    return Path(os.environ.get(SECRETS_FILE_ENV) or DEFAULT_SECRETS_FILE).expanduser()


def _read_named_value(path: Path, name: str) -> str | None:
    """Return the value of ``name`` in a KEY=VALUE file, or None. Other lines are skipped unread."""
    if not path.is_file():
        return None
    if path.stat().st_mode & (stat.S_IRWXG | stat.S_IRWXO):
        print(
            f"commatlas: warning: {path} is readable by other users; run chmod 600 on it.",
            file=sys.stderr,
        )
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line.startswith("export "):
            line = line[len("export ") :].lstrip()
        key, sep, value = line.partition("=")
        if not sep or key.strip() != name:
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        return value or None
    return None


def load_named_secret(name: str) -> bool:
    """Put the value of ``name`` from the secrets file into this process's environment, unless
    it is already set there, and say whether the process now has it. The value is never
    returned, printed or logged, and the parent shell's environment is not touched."""
    if os.environ.get(name, "").strip():
        return True
    value = _read_named_value(_secrets_file(), name)
    if not value:
        return False
    os.environ[name] = value
    return True


def load_api_key() -> str:
    """Return the OpenAlex API key from the environment or the secrets file.

    Raises MissingKeyError (whose message never contains a key) when neither has it.
    """
    value = os.environ.get(KEY_NAME, "").strip()
    if value:
        return value
    path = _secrets_file()
    value = _read_named_value(path, KEY_NAME)
    if value:
        return value
    raise MissingKeyError(
        f"{KEY_NAME} is not set. Set it in the environment, or add a line {KEY_NAME}=... to "
        f"{path} (chmod 600). A free key comes from https://openalex.org/settings/api."
    )


def user_agent() -> str:
    """A User-Agent that names the client and its libraries; a contact only if one is configured."""
    agent = (
        f"commatlas/{__version__} pyalex/{pyalex.__version__} "
        f"python-requests/{requests.__version__}"
    )
    contact = os.environ.get(CONTACT_ENV, "").strip()
    return f"{agent} (+{contact})" if contact else agent


@dataclass(frozen=True)
class Paths:
    """Where CommAtlas reads and writes. ``raw`` may be a symlink to an external drive."""

    data: Path

    @classmethod
    def default(cls) -> Paths:
        return cls(Path(os.environ.get(DATA_DIR_ENV) or "data"))

    @property
    def raw(self) -> Path:
        return self.data / "raw"

    @property
    def interim(self) -> Path:
        return self.data / "interim"

    @property
    def journals(self) -> Path:
        return self.data / "journals.csv"

    @property
    def usage_log(self) -> Path:
        return self.data / "usage_log.csv"

    @property
    def exclusions(self) -> Path:
        return self.data / "exclusions.csv"

    @property
    def results(self) -> Path:
        """Tracked review files for the maintainer, beside the data directory."""
        return self.data.parent / "results"

    @property
    def external(self) -> Path:
        return self.data / "external"
