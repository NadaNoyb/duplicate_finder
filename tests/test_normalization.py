"""Tester for normalisering av filnavn (fase 2, kap. 8)."""

from core.normalization import DEFAULT_RULES, NameNormalizer


def test_original_name_preserved():
    n = NameNormalizer()
    result = n.normalize("Tegning rev A.pdf")
    assert result.original_name == "Tegning rev A.pdf"
    assert result.extension == "pdf"
    assert result.stem == "Tegning rev A"


def test_case_insensitive_by_default():
    n = NameNormalizer()
    assert n.normalize("Tegning.pdf").normalized_name == \
        n.normalize("TEGNING.pdf").normalized_name


def test_case_sensitive_option():
    n = NameNormalizer(case_sensitive=True)
    assert n.normalize("Tegning.pdf").normalized_name != \
        n.normalize("TEGNING.pdf").normalized_name


def test_revision_patterns_normalized():
    n = NameNormalizer()
    base = n.normalize("Tegning.pdf").normalized_name
    for name in ("Tegning rev A.pdf", "Tegning rev 1.pdf", "Tegning (1).pdf",
                 "Tegning - Copy.pdf", "Tegning_backup.pdf", "Tegning v2.pdf",
                 "Tegning revision 3.pdf", "Tegning version 2.pdf"):
        assert n.normalize(name).normalized_name == base, name


def test_revision_label_detected():
    n = NameNormalizer()
    result = n.normalize("Motor_rev_B.pdf")
    assert result.revision_label == "rev b"
    assert result.rules_applied


def test_no_revision_label_for_copy():
    n = NameNormalizer()
    result = n.normalize("Tegning (1).pdf")
    assert result.revision_label is None


def test_rules_applied_recorded():
    n = NameNormalizer()
    result = n.normalize("Tegning rev A (2).pdf")
    assert "letter-revision" in result.rules_applied
    assert "paren-number" in result.rules_applied


def test_conservative_no_aggressive_removal():
    # Ord som kan være del av det egentlige navnet skal ikke fjernes.
    n = NameNormalizer()
    assert n.normalize("Reversal.pdf").normalized_name == "reversal"
    assert n.normalize("vinter.pdf").normalized_name == "vinter"
    assert n.normalize("Copywriting 101.pdf").normalized_name == \
        "copywriting 101"


def test_whitespace_normalized():
    n = NameNormalizer()
    assert n.normalize("  Min   tegning.pdf").normalized_name == \
        n.normalize("Min tegning.pdf").normalized_name


def test_custom_rules():
    n = NameNormalizer(rules=[("utkast", r"\butkast$")])
    assert n.normalize("Tegning utkast.pdf").normalized_name == \
        n.normalize("Tegning.pdf").normalized_name


def test_default_rules_are_compilable():
    # Alle standardregler må være gyldige regexer.
    for name, pattern in DEFAULT_RULES:
        NameNormalizer(rules=[(name, pattern)])