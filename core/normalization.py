"""Normalisering av filnavn (Fase 2, jfr. PROJECT_SPEC.md kap. 8).

Normaleringen beholder alltid originalnavnet uendret og produserer et
separat normalisert sammenligningsnavn. Hvilke regler som ble brukt på en
gitt fil registreres og kan vises til brukeren.

Reglene er bevisst konservative: kun suffiksplasserte mønstre fjernes,
aldri forekomster inne i navnet (kap. 8 punkt 7).
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

# Standardregler: (navn, mønster, prioritert rekkefølge).
# Mønsterne matcher kun på slutten av navnet (før endelse) slik at ord som
# kan være del av det egentlige navnet ikke fjernes.
DEFAULT_RULES: list[tuple[str, str]] = [
    # Revisjonsmønstre: "rev a", "rev 1", "revision 2", "version 3", "v4".
    # Skilletegn (_/-) tillates mellom ordene og i "Motor_rev_B"-stil, men
    # aldri inne i selve tallet/bokstaven.
    ("revision", r"(?:revision|rev)[\s_.-]*[0-9]+[a-z]?$"),
    ("letter-revision", r"(?:^|[\s_-])rev[\s_.-]*[a-z]$"),
    ("version", r"(?:version|versjon)[\s_.-]*[0-9]+[a-z]?$"),
    ("short-version", r"(?:^|[\s_-])v[\s_.-]*[0-9]+[a-z]?$"),
    # Kopimønstre: "(1)", "copy", "copy 2", "backup", "_backup", "-kopi"
    ("paren-number", r"\(\s*[0-9]+\s*\)$"),
    ("copy", r"\bcopy(?:\s*[0-9]+)?$"),
    ("backup", r"[\s_-]*backup(?:\s*[0-9]+)?$"),
    ("kopi", r"\bkopi(?:\s*[0-9]+)?$"),
]


@dataclass(frozen=True)
class NormalizationResult:
    """Resultat av normalisering av ett filnavn."""

    original_name: str
    stem: str
    extension: str
    normalized_name: str
    revision_label: str | None
    rules_applied: list[str] = field(default_factory=list)


class NameNormalizer:
    """Normaliserer filnavn med konfigurerbare, konservative regler."""

    def __init__(
        self,
        rules: list[tuple[str, str]] | None = None,
        case_sensitive: bool = False,
        strip_accents: bool = False,
    ) -> None:
        self._rules = rules if rules is not None else list(DEFAULT_RULES)
        self._case_sensitive = case_sensitive
        self._strip_accents = strip_accents
        self._compiled = [
            (name, re.compile(pattern, re.IGNORECASE))
            for name, pattern in self._rules
        ]

    def normalize(self, file_name: str) -> NormalizationResult:
        stem, extension = _split_extension(file_name)
        working = stem
        applied: list[str] = []
        revision_label: str | None = None

        # Gjentas slik at "Tegning rev A (1)" fjerner begge suffiksene.
        changed = True
        while changed:
            changed = False
            for name, pattern in self._compiled:
                new = pattern.sub("", working).rstrip()
                if new != working and new:
                    match = pattern.search(working)
                    if match and revision_label is None:
                        revision_label = _classify_label(name, match.group(0)) \
                            or None
                    working = new
                    applied.append(name)
                    changed = True
                    break

        normalized = _collapse_whitespace(working)
        if not self._case_sensitive:
            normalized = normalized.casefold()
        if self._strip_accents:
            normalized = _remove_accents(normalized)

        return NormalizationResult(
            original_name=file_name,
            stem=stem,
            extension=extension,
            normalized_name=normalized,
            revision_label=revision_label,
            rules_applied=applied,
        )


def _split_extension(file_name: str) -> tuple[str, str]:
    """Del filnavn i stub og endelse (kap. 8 punkt 3)."""
    if file_name.startswith("."):
        # Skjulte filer som ".bashrc" har ingen endelse.
        return file_name, ""
    dot = file_name.rfind(".")
    if dot <= 0:
        return file_name, ""
    return file_name[:dot], file_name[dot + 1 :]


# Regler som markerer en fil som revisjon (brukes også av kandidatanalysen).
REVISION_RULES = {"revision", "version", "short-version", "letter-revision"}


def _classify_label(rule_name: str, matched: str) -> str:
    """Lesbart revisjons-/kopimærke fra det tekstsnoet som matchet."""
    if rule_name not in REVISION_RULES:
        return ""
    # «Motor_rev_B» blir til «rev b».
    return re.sub(r"[\s_.-]+", " ", matched).strip().lower()


def _collapse_whitespace(text: str) -> str:
    """Normaliser gjentatte mellomrom og vanlige skilletegn (kap. 8 punkt 5)."""
    text = text.replace("\u00a0", " ")
    text = re.sub(r"[\s_\-]+", " ", text)
    return text.strip()


def _remove_accents(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text)
    return "".join(c for c in decomposed if unicodedata.category(c) != "Mn")