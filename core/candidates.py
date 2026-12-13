"""Kandidatgruppering for duplikater (Fase 2, jfr. PROJECT_SPEC.md kap. 9).

Kategoriserer filer i grupper etter normalisert navn, filstørrelse,
revisjonsmønstre og mulige språkmerker. Uten innholdshashing (fase 3) kan
filene aldri bekreftes som duplikater.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum

from core.normalization import (
    REVISION_RULES,
    NameNormalizer,
    NormalizationResult,
)


class Category(str, Enum):
    STRONG = "strong"        # 9.2: samme normaliserte navn og størrelse
    POSSIBLE = "possible"    # 9.3: samme eksakte filnavn, ulik størrelse
    WEAK = "weak"            # 9.4: samme størrelse, ulike navn
    REVISION = "revision"    # 9.5: revisjonsfamilie
    LANGUAGE_VARIANT = "language_variant"


_LANGUAGE_SUFFIX = re.compile(
    r"^(?P<base>.+?)[\s_-]+(?P<language>[a-z]{2,3})"
    r"(?:[\s_-]+(?P<region>\d{4}))?$",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class CandidateFile:
    """Minimal filinformasjon til bruk i kandidatanalysen."""

    file_id: int
    file_name: str
    size_bytes: int
    relative_path: str = ""


@dataclass
class CandidateGroup:
    """Én gruppe kandidater med forklaring på hvorfor filene er gruppert."""

    category: Category
    files: list[CandidateFile] = field(default_factory=list)
    explanations: list[str] = field(default_factory=list)

    @property
    def size_bytes(self) -> int | None:
        sizes = {f.size_bytes for f in self.files}
        return sizes.pop() if len(sizes) == 1 else None


@dataclass
class CandidateAnalysis:
    """Resultat av kandidatanalysen for en filsamling."""

    groups: list[CandidateGroup] = field(default_factory=list)
    revision_families: list[CandidateGroup] = field(default_factory=list)


def analyze_candidates(
    files: list[CandidateFile],
    normalizer: NameNormalizer | None = None,
) -> CandidateAnalysis:
    """Grupper filer i kandidater og revisjonsfamilier.

    Revisjonsfamilier har førsteprioritet: en fil som tilhører en
    revisjonsfamilie skal ikke også dukke opp i en kandidatgruppe for
    normalisert navn (kap. 9.5 – aldri merger revisjoner med duplikater).
    """
    normalizer = normalizer or NameNormalizer()
    normalized: dict[int, NormalizationResult] = {}
    for f in files:
        normalized[f.file_id] = normalizer.normalize(f.file_name)

    # 1. Språkmerker som _De_0417, _Pl og _AGA kan markere innhold med
    #    ulikt språk. Dette er navnebaserte forslag, ikke bekreftede kopier.
    language_variants: dict[tuple[str, str], list[tuple[CandidateFile, str]]] = {}
    untagged_stems: dict[tuple[str, str], list[CandidateFile]] = {}
    for f in files:
        norm = normalized[f.file_id]
        key_extension = norm.extension.casefold()
        match = _LANGUAGE_SUFFIX.fullmatch(norm.stem)
        if match:
            key = (match.group("base").casefold(), key_extension)
            label = match.group("language")
            if match.group("region"):
                label += f"_{match.group('region')}"
            language_variants.setdefault(key, []).append((f, label))
        else:
            untagged_stems.setdefault(
                (norm.stem.casefold(), key_extension), []
            ).append(f)

    groups: list[CandidateGroup] = []
    language_file_ids: set[int] = set()
    for (base_name, _extension), variants in language_variants.items():
        base_files = untagged_stems.get((base_name, _extension), [])
        members = [f for f, _label in variants] + base_files
        if len(members) < 2:
            continue
        language_file_ids.update(f.file_id for f in members)
        labels_by_key: dict[str, str] = {}
        for _file, label in variants:
            labels_by_key.setdefault(label.casefold(), label)
        labels = sorted(labels_by_key.values(), key=str.casefold)
        groups.append(
            CandidateGroup(
                category=Category.LANGUAGE_VARIANT,
                files=sorted(
                    members,
                    key=lambda f: (
                        f.file_name.casefold(),
                        f.relative_path.casefold(),
                    ),
                ),
                explanations=[
                    f"Felles filnavn før språkmerke «{base_name}»",
                    f"Mulige språkmerker: {', '.join(labels)}",
                    "Filene kan ha ulikt innhold; kontroller dem før sletting",
                ],
            )
        )

    # 2. Revisjonsfamilier grupperes etter base-navn, også når revisjonene
    #    har ulik størrelse. Dette gjør mulige revisjoner synlige uten å
    #    bekrefte at filene er duplikater.
    revision_buckets: dict[str, list[CandidateFile]] = {}
    for f in files:
        if f.file_id in language_file_ids:
            continue
        norm = normalized[f.file_id]
        if not norm.revision_label:
            continue
        # Kun ekte revisjonsmerker (rev/version/v) teller; rene kopimønstre
        # som «(1)» skal ikke danne revisjonsfamilier.
        if not any(r in REVISION_RULES for r in norm.rules_applied):
            continue
        revision_buckets.setdefault(norm.normalized_name, []).append(f)

    revision_file_ids: set[int] = set()
    families: list[CandidateGroup] = []
    for base_name, revisions in revision_buckets.items():
        base_files = [
            f
            for f in files
            if normalized[f.file_id].normalized_name == base_name
            and not normalized[f.file_id].revision_label
            and f.file_id not in language_file_ids
        ]
        members = revisions + base_files
        if len(members) < 2:
            continue
        revision_file_ids.update(f.file_id for f in members)
        sizes = {f.size_bytes for f in members}
        size_explanation = (
            f"Samme størrelse ({members[0].size_bytes} bytes)"
            if len(sizes) == 1
            else "Ulike filstørrelser – kan være ulike revisjoner"
        )
        labels = sorted(
            normalized[f.file_id].revision_label or "" for f in revisions
        )
        families.append(
            CandidateGroup(
                category=Category.REVISION,
                files=sorted(
                    members,
                    key=lambda f: (
                        f.file_name.casefold(),
                        f.relative_path.casefold(),
                    ),
                ),
                explanations=[
                    f"Samme base-navn «{base_name}»",
                    size_explanation,
                    f"Revisjonsmerker: {', '.join(labels)}",
                ],
            )
        )

    # 3. Sterke kandidater: normalisert navn + størrelse.
    strong_buckets: dict[tuple[str, int], list[CandidateFile]] = {}
    for f in files:
        if f.file_id in revision_file_ids | language_file_ids:
            continue
        norm = normalized[f.file_id]
        strong_buckets.setdefault((norm.normalized_name, f.size_bytes), []).append(f)

    for members in strong_buckets.values():
        if len(members) < 2:
            continue
        norm = normalized[members[0].file_id]
        explanations = [
            f"Samme normaliserte navn «{norm.normalized_name}»",
            f"Samme størrelse ({members[0].size_bytes} bytes)",
        ]
        if norm.rules_applied:
            explanations.append(
                "Normaliseringsregler brukt: " + ", ".join(norm.rules_applied)
            )
        groups.append(
            CandidateGroup(
                category=Category.STRONG,
                files=sorted(members, key=lambda f: f.file_name),
                explanations=explanations,
            )
        )

    # 4. Mulige duplikater: eksakt filnavn, ulik størrelse.
    name_buckets: dict[str, list[CandidateFile]] = {}
    for f in files:
        if f.file_id in revision_file_ids | language_file_ids:
            continue
        name_buckets.setdefault(f.file_name, []).append(f)

    for members in name_buckets.values():
        if len(members) < 2:
            continue
        sizes = {f.size_bytes for f in members}
        if len(sizes) == 1:
            continue  # Allerede fanget opp som sterk kandidat.
        groups.append(
            CandidateGroup(
                category=Category.POSSIBLE,
                files=sorted(members, key=lambda f: f.file_name),
                explanations=[
                    "Samme eksakte filnavn",
                    "Ulik filstørrelse – kan være ulike revisjoner",
                ],
            )
        )

    # 5. Svake kandidater: kun samme størrelse, ulike navn.
    #    Grupperes per størrelse, kun mellom _MIN_WEAK_GROUP og
    #    _MAX_WEAK_GROUP (kap. 19: unngå støy fra tusenvis av like størrelser).
    size_buckets: dict[int, list[CandidateFile]] = {}
    claimed = revision_file_ids | language_file_ids | {
        f.file_id for g in groups for f in g.files
    }
    for f in files:
        if f.file_id not in claimed:
            size_buckets.setdefault(f.size_bytes, []).append(f)

    for size, members in size_buckets.items():
        if not _MIN_WEAK_GROUP <= len(members) <= _MAX_WEAK_GROUP:
            continue
        groups.append(
            CandidateGroup(
                category=Category.WEAK,
                files=sorted(members, key=lambda f: f.file_name),
                explanations=[
                    f"Samme filstørrelse ({size} bytes), ulike filnavn",
                ],
            )
        )

    groups.sort(key=lambda g: (g.category.value, -len(g.files)))
    return CandidateAnalysis(groups=groups, revision_families=families)


# Svake kandidater utenfor dette intervallet utelates: for små grupper er
# like størrelser uten mening, og store grupper er for støyende.
_MIN_WEAK_GROUP = 2
_MAX_WEAK_GROUP = 20