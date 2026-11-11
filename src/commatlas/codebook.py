"""The CommAtlas codebook, kept in reliacode's format (``codebooks/commatlas_v0.yaml``).

reliacode validates the file and gives its content hash, a fingerprint of what the codebook
says, so that coded data can be tied to the exact codebook used. See ``docs/codebook.md``.
"""

from __future__ import annotations

from pathlib import Path

import reliacode

#: The codebook in use for the gold set (v0, a draft).
DEFAULT_CODEBOOK = Path("codebooks/commatlas_v0.yaml")


def load(path: Path = DEFAULT_CODEBOOK) -> reliacode.Codebook:
    """Load and validate a codebook; raises ``reliacode.CodebookError`` listing every problem."""
    return reliacode.load_codebook(path)


def coding_columns(codebook: reliacode.Codebook) -> list[str]:
    """One column per codebook variable, in codebook order, for a coding sheet."""
    return [v.name for v in codebook.variables]


def label(codebook: reliacode.Codebook) -> str:
    """'commatlas v0 sha256:…', for a coding sheet's codebook column."""
    return f"{codebook.name} v{codebook.version} {codebook.content_hash()}"
