"""Tester for kandidatanalysen (fase 2, kap. 9)."""

from core.candidates import Category, CandidateFile, analyze_candidates


def _f(file_id, name, size=100, path=""):
    return CandidateFile(file_id=file_id, file_name=name,
                         size_bytes=size, relative_path=path)


def test_strong_candidate_same_normalized_name_and_size():
    files = [_f(1, "Tegning.pdf"), _f(2, "Tegning (1).pdf"),
             _f(3, "TEGNING.pdf")]
    result = analyze_candidates(files)
    strong = [g for g in result.groups if g.category == Category.STRONG]
    assert len(strong) == 1
    assert len(strong[0].files) == 3
    assert strong[0].size_bytes == 100


def test_strong_candidate_has_explanation():
    files = [_f(1, "Tegning.pdf"), _f(2, "Tegning (2).pdf")]
    result = analyze_candidates(files)
    strong = [g for g in result.groups if g.category == Category.STRONG]
    assert strong
    assert any("normaliserte navn" in e for e in strong[0].explanations)


def test_revision_family_grouped_separately():
    files = [_f(1, "Motor.pdf"), _f(2, "Motor_rev_A.pdf"),
             _f(3, "Motor_rev_B.pdf")]
    result = analyze_candidates(files)
    assert len(result.revision_families) == 1
    family = result.revision_families[0]
    assert family.category == Category.REVISION
    assert len(family.files) == 3
    # Revisjonsfamilier skal ikke også bli kandidater.
    assert not any(
        {f.file_id for f in g.files} & {1, 2, 3}
        for g in result.groups if g.category != Category.REVISION
    )


def test_revision_family_includes_different_sizes():
    files = [
        _f(1, "Motor.pdf", size=100),
        _f(2, "Motor_rev_A.pdf", size=120),
    ]

    result = analyze_candidates(files)

    assert len(result.revision_families) == 1
    family = result.revision_families[0]
    assert {file.file_id for file in family.files} == {1, 2}
    assert any("Ulike filstørrelser" in text for text in family.explanations)
    assert "Revisjonsmerker: rev a" in family.explanations


def test_language_variants_with_different_sizes_form_possible_duplicate_group():
    files = [
        _f(1, "1869_v1.2.hdf", size=2_686_976),
        _f(2, "1869_v1.2_AGA.hdf", size=3_702_784),
        _f(3, "1869_v1.2_De_0417.hdf", size=2_670_592),
        _f(4, "1869_v1.2_Pl.hdf", size=2_703_360),
    ]

    result = analyze_candidates(files)

    language_groups = [
        group for group in result.groups
        if group.category == Category.LANGUAGE_VARIANT
    ]
    assert len(language_groups) == 1
    assert {file.file_id for file in language_groups[0].files} == {1, 2, 3, 4}
    assert any(
        "AGA, De_0417, Pl" in text
        for text in language_groups[0].explanations
    )
    assert not any(
        {file.file_id for file in group.files} & {1, 2, 3, 4}
        for group in result.groups
        if group.category != Category.LANGUAGE_VARIANT
    )


def test_single_language_suffix_without_matching_file_is_not_a_group():
    result = analyze_candidates([_f(1, "document_Pl.pdf")])

    assert not any(
        group.category == Category.LANGUAGE_VARIANT for group in result.groups
    )


def test_possible_duplicate_same_name_different_size():
    files = [_f(1, "Tegning.pdf", size=100), _f(2, "Tegning.pdf", size=200)]
    result = analyze_candidates(files)
    possible = [g for g in result.groups if g.category == Category.POSSIBLE]
    assert len(possible) == 1
    assert len(possible[0].files) == 2


def test_weak_candidate_same_size_different_names():
    files = [_f(1, "A.pdf", size=500), _f(2, "B.pdf", size=500)]
    result = analyze_candidates(files)
    weak = [g for g in result.groups if g.category == Category.WEAK]
    assert len(weak) == 1


def test_large_weak_group_skipped():
    # Støyende grupper av like størrelser skal ikke grupperes som svake.
    files = [_f(i, f"fil{i}.pdf", size=42) for i in range(50)]
    result = analyze_candidates(files)
    assert not any(g.category == Category.WEAK for g in result.groups)


def test_no_groups_for_unique_files():
    files = [_f(1, "A.pdf", size=1), _f(2, "B.pdf", size=2),
             _f(3, "C.pdf", size=3)]
    result = analyze_candidates(files)
    assert not result.groups
    assert not result.revision_families


def test_single_revision_without_base_is_not_a_family():
    files = [_f(1, "Motor_rev_A.pdf", size=999)]
    result = analyze_candidates(files)
    assert not result.revision_families
