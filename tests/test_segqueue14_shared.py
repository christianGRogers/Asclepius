"""SegQueue14's shared package: the 14 classes, the protocol, the plan, the NIfTI
header reader and the per-class scoring rule. No Girder, no Slicer.

``segqueue14`` lives in this repository's ``src/``. The suite may be running
against an installed copy of ``segtrain`` from another checkout that predates it,
so ``src/`` is appended to the path -- appended, not prepended, so every module
the rest of the suite already resolves keeps resolving to the same file.
"""

import gzip
import struct
import sys
from pathlib import Path

import pytest

_SRC = Path(__file__).resolve().parents[1] / "src"
if str(_SRC) not in sys.path:
    sys.path.append(str(_SRC))

from segqueue import protocol as live_protocol  # noqa: E402
from segqueue14 import (  # noqa: E402
    PROTOCOL_VERSION,
    labels,
    nifti,
    protocol,  # noqa: E402
)
from segqueue14 import plan as sqplan  # noqa: E402
from segqueue14 import scoring as sq  # noqa: E402

# ------------------------------------------------------------------ classes


def test_four_classes_in_order():
    # D25: LM, LAD, LCx, RCA as 1..4, the coronary_branches order.
    assert labels.NAMES == ["LM", "LAD", "LCx", "RCA"]
    assert [labels.LABEL_VALUES[n] for n in labels.NAMES] == [1, 2, 3, 4]
    assert labels.N_CLASSES == 4


def test_imagecas_x_collapses_by_territory():
    # D1: a branch takes its parent's class; D1b: the ramus is LCx. "Other" (14)
    # has no fixed parent and is left out of the table.
    icx = {"LM": 1, "LAD": 2, "LCx": 3, "D1": 4, "D2": 5, "OM1": 6, "OM2": 7, "IM": 8,
           "RCA": 9, "R-PDA": 10, "R-PLA": 11, "L-PDA": 12, "L-PLA": 13}
    parent = {"LM": "LM", "LAD": "LAD", "D1": "LAD", "D2": "LAD",
              "LCx": "LCx", "OM1": "LCx", "OM2": "LCx", "IM": "LCx",
              "L-PDA": "LCx", "L-PLA": "LCx",
              "RCA": "RCA", "R-PDA": "RCA", "R-PLA": "RCA"}
    for name, value in icx.items():
        assert labels.ICX14_TO_4[value] == labels.LABEL_VALUES[parent[name]], name
    assert 14 not in labels.ICX14_TO_4


def test_the_collapse_agrees_with_the_training_conversion():
    np = pytest.importorskip("numpy")
    pytest.importorskip("scipy")
    from segtrain.reads import icx_to_territory

    values = np.arange(0, 14, dtype=np.uint8).reshape(1, 1, -1)
    expected = np.array([0] + [labels.ICX14_TO_4[v] for v in range(1, 14)], np.uint8)
    assert np.array_equal(icx_to_territory(values).ravel(), expected)


def test_only_lad_lcx_and_rca_are_required():
    # D13.
    assert labels.REQUIRED == ["LAD", "LCx", "RCA"]
    required = [s["name"] for s in labels.segment_dicts() if s["required"]]
    assert required == ["LAD", "LCx", "RCA"]


def test_colours_are_distinct_and_every_segment_has_a_one_line_hint():
    colours = [tuple(s["color"]) for s in labels.segment_dicts()]
    assert len(set(colours)) == labels.N_CLASSES
    for spec in labels.segment_dicts():
        assert spec["hint"] and "\n" not in spec["hint"] and len(spec["hint"]) < 80
        assert all(0.0 <= c <= 1.0 for c in spec["color"])


def test_segments_round_trip_through_the_live_segment_spec():
    specs = labels.segment_specs()
    assert [s.to_dict() for s in specs] == labels.segment_dicts()


def test_label_config_matches_the_segment_table():
    from segtrain.config import load_label_set

    labels_dir = Path(__file__).resolve().parents[1] / "configs" / "labels"
    label_set = load_label_set(labels.LABEL_SET_NAME, labels_dir=labels_dir)
    assert label_set.names == labels.NAMES
    assert label_set.labels == labels.LABEL_VALUES
    assert not label_set.source_values, "ImageCAS-X values are our values"


def test_the_instructions_are_the_project_leads_text():
    text = labels.INSTRUCTIONS
    for phrase in ("starts as a full copy of the vessel seed", "and is hidden",
                   "cut it down", "contrast-filled lumen",
                   "takes the class of the vessel it comes off",
                   "A ramus intermedius is always LCx",
                   "erase everything that belongs to another class",
                   "Note anything unusual."):
        assert phrase in text
    # D38: the overlap requirement is no longer stated.
    assert "cannot be submitted" not in text
    assert "two classes" not in text


def test_the_overlap_refusal_names_every_pair():
    # D26.
    assert labels.overlap_message([]) == ""
    text = labels.overlap_message([("LM", "LAD", 10), ("LAD", "LCx", 5)])
    assert text.startswith("LM and LAD share 10 voxels; LAD and LCx share 5 voxels.")
    assert "exactly one class" in text


@pytest.mark.parametrize("counts, missing", [
    ({"LAD": 5, "LCx": 3, "RCA": 9}, []),
    ({"LAD": 5, "LCx": 0, "RCA": 9}, ["LCx"]),
    ({"LAD": 5}, ["LCx", "RCA"]),
    ({}, ["LAD", "LCx", "RCA"]),
    ({"LAD": "7", "LCx": None, "RCA": "x"}, ["LCx", "RCA"]),
    ({"LAD": 1, "LCx": 1, "RCA": 1, "LM": 0, "Other": 0}, []),
])
def test_missing_required(counts, missing):
    assert labels.missing_required(counts) == missing


def test_missing_required_message_names_the_classes():
    assert labels.missing_required_message([]) == ""
    one = labels.missing_required_message(["RCA"])
    assert one.startswith("RCA is empty")
    two = labels.missing_required_message(["LCx", "RCA"])
    assert two.startswith("LCx and RCA are empty")


# ----------------------------------------------------------------- protocol


def test_routes_live_under_their_own_prefix():
    assert protocol.path(protocol.NEXT) == "segqueue14/next"
    assert protocol.path(protocol.CASE_ASSET, case_id="c", kind="prelabel") == \
        "segqueue14/case/c/asset/prelabel"
    assert protocol.API_PREFIX != live_protocol.API_PREFIX
    assert protocol.PROTOCOL_HEADER != live_protocol.PROTOCOL_HEADER


def test_the_reference_is_reviewer_only():
    # "seed" is an asset again, but it is the pool's own TotalSegmentator mask
    # (D23); the live ImageCAS seed is still never shipped (D8, server tests).
    assert protocol.ASSET_SEED == "seed"
    assert protocol.ASSET_PRELABEL in protocol.ASSET_KINDS
    assert protocol.ASSET_REFERENCE not in protocol.ASSET_KINDS
    assert protocol.ASSET_REFERENCE in protocol.REVIEW_ASSET_KINDS


def test_the_current_client_is_accepted():
    protocol.check_client_protocol(PROTOCOL_VERSION)
    protocol.check_client_protocol(str(PROTOCOL_VERSION))


def test_the_0_17_module_is_still_accepted():
    # D44: protocol 18 adds the extended classes; 0.17.x (protocol 17) keeps working.
    # #315: protocol 19 opens a reopened case from the annotator's own read.
    # Protocol 20: "My submissions" (recall); 17-19 keep working.
    # Protocol 21: defect cases; 17-20 keep working.
    assert PROTOCOL_VERSION == 22
    assert protocol.MIN_CLIENT_PROTOCOL == 17
    protocol.check_client_protocol(17)
    protocol.check_client_protocol("17")


@pytest.mark.parametrize("sent", [None, "", 0, 1, 16, "garbage"])
def test_an_old_or_foreign_client_is_told_to_update_the_segqueue14_module(sent):
    with pytest.raises(protocol.ProtocolError) as info:
        protocol.check_client_protocol(sent)
    assert info.value.code == protocol.ERR_CLIENT_TOO_OLD
    assert "Update the SegQueue14 module" in str(info.value)
    assert info.value.detail["minProtocol"] == protocol.MIN_CLIENT_PROTOCOL


def test_the_live_client_protocol_is_refused():
    # A live SegQueue module pointed at /segqueue14 would send protocol 1.
    from segqueue import PROTOCOL_VERSION as LIVE

    with pytest.raises(protocol.ProtocolError):
        protocol.check_client_protocol(LIVE)


def test_assignment_info_carries_the_prelabel_and_round_trips():
    info = protocol.AssignmentInfo14(assignment_id="a", case_id="c", case_name="imagecas_0002",
                                     has_region=True, has_prelabel=True,
                                     prelabel_version="icx14-v1")
    data = info.to_dict()
    assert data["hasPrelabel"] is True and data["prelabelVersion"] == "icx14-v1"
    assert data["hasSeed"] is False
    assert "kind" not in data, "blind means blind"
    assert protocol.AssignmentInfo14.from_dict(data) == info
    # An older reader still understands the shape.
    assert live_protocol.AssignmentInfo.from_dict(data).case_name == "imagecas_0002"


# --------------------------------------------------------------------- plan


@pytest.mark.parametrize("name, n", [
    ("imagecas_0002", 2), ("imagecas_1000", 1000), ("imagecas_0000", None),
    ("imagecas_1001", None), ("c0001", None), ("asoca_1", None)])
def test_imagecas_ids(name, n):
    assert sqplan.imagecas_id(name) == n


@pytest.mark.parametrize("filename, case", [
    ("c0001.nii.gz", "imagecas_0002"),        # the model's own naming, id - 1
    ("c0999.nii.gz", "imagecas_1000"),
    ("imagecas_0002.nii.gz", "imagecas_0002"),
    ("imagecas_0002.prelabel.nii.gz", "imagecas_0002"),
    ("asoca_17.nii.gz", "asoca_17"),
    ("/x/y/c0000.nii", "imagecas_0001"),
])
def test_prediction_files_map_to_cases(filename, case):
    assert sqplan.case_name_for_prediction(filename) == case


def test_reference_items_map_by_metadata_first():
    assert sqplan.case_name_for_reference("2.coronary.nii.gz") == "imagecas_0002"
    assert sqplan.case_name_for_reference(
        "2.coronary.nii.gz", {"segqueue_case": "imagecas_0002"}) == "imagecas_0002"
    assert sqplan.case_name_for_reference(
        "weird.nii.gz", {"segqueue_case": "imagecas_0042"}) == "imagecas_0042"
    assert sqplan.case_name_for_reference("readme.txt") is None


def test_split_lists_parse_in_every_spelling_and_refuse_overlap():
    splits = sqplan.splits_from_lists({
        "train": "1 2 3\n4,5", "val": "imagecas_0006 c0006", "test": "8.coronary.nii.gz",
        "exclude": "9", "readme": "10"})
    assert splits == {1: "train", 2: "train", 3: "train", 4: "train", 5: "train",
                      6: "val", 7: "val", 8: "test", 9: "exclude"}
    with pytest.raises(ValueError, match="both"):
        sqplan.splits_from_lists({"train": "1 2", "test": "2"})


@pytest.mark.parametrize("filename, split", [
    ("train.txt", "train"), ("val.txt", "val"), ("test_list.txt", "test"),
    ("exclude.txt", "exclude"), ("validation.csv", "val"), ("notes.txt", None),
    ("train.nii.gz", None)])
def test_split_list_names(filename, split):
    assert sqplan.split_list_name(filename) == split


def _icx_population(n_train=560, n_val=80, n_test=160, n_unlabelled=200):
    """A stand-in for ImageCAS: ids 1..1000 with ImageCAS-X's split sizes."""
    ids = list(range(1, n_train + n_val + n_test + n_unlabelled + 1))
    splits, refs = {}, []
    for i, n in enumerate(ids):
        split = ("train" if i < n_train else "val" if i < n_train + n_val
                 else "test" if i < n_train + n_val + n_test else "exclude")
        splits[n] = split
        if split != "exclude":
            refs.append(sqplan.case_name_for_imagecas_id(n))
    names = [sqplan.case_name_for_imagecas_id(n) for n in ids]
    return names, splits, refs


def test_the_plan_orders_trainval_then_unlabelled_then_test():
    names, splits, refs = _icx_population()
    plans, problems = sqplan.plan_imagecas_cases(names, splits, refs)
    assert not problems
    tiers = [p.tier for p in plans]
    # Serve order is the plan order: a block per tier, in D14/D16's order.
    blocks = [t for i, t in enumerate(tiers) if i == 0 or tiers[i - 1] != t]
    assert blocks == [sqplan.TIER_ICX_TRAINVAL, sqplan.TIER_UNLABELLED, sqplan.TIER_ICX_TEST]
    assert tiers.count(sqplan.TIER_ICX_TRAINVAL) == 640
    assert tiers.count(sqplan.TIER_UNLABELLED) == 200
    assert tiers.count(sqplan.TIER_ICX_TEST) == 160
    priorities = [p.priority for p in plans]
    assert priorities == sorted(priorities, reverse=True)


def test_reads_are_one_per_imagecas_x_case_two_per_unlabelled_plus_ten_percent():
    names, splits, refs = _icx_population()
    plans, _ = sqplan.plan_imagecas_cases(names, splits, refs)
    by = {p.name: p for p in plans}
    unlabelled = [p for p in plans if p.tier == sqplan.TIER_UNLABELLED]
    assert all(p.replicas == 2 and not p.blind_duplicate and not p.has_reference
               for p in unlabelled)
    icx = [p for p in plans if p.has_reference]
    dups = [p for p in icx if p.blind_duplicate]
    assert all(p.replicas == (2 if p.blind_duplicate else 1) for p in icx)
    # 10 % of each split: 56 + 8 + 16.
    assert len([p for p in dups if p.split == "train"]) == 56
    assert len([p for p in dups if p.split == "val"]) == 8
    assert len([p for p in dups if p.split == "test"]) == 16
    assert by["imagecas_0001"].kind == sqplan.KIND_REFERENCE
    assert unlabelled[0].kind == sqplan.KIND_PAIRED


def test_the_duplicate_choice_is_stable_and_configurable():
    names, splits, refs = _icx_population()
    a, _ = sqplan.plan_imagecas_cases(names, splits, refs)
    b, _ = sqplan.plan_imagecas_cases(list(reversed(names)), splits, refs)
    assert {p.name for p in a if p.blind_duplicate} == {p.name for p in b if p.blind_duplicate}
    none, _ = sqplan.plan_imagecas_cases(names, splits, refs, duplicate_fraction=0.0)
    assert not any(p.blind_duplicate for p in none)
    quarter, _ = sqplan.plan_imagecas_cases(names, splits, refs, duplicate_fraction=0.25)
    assert sum(p.blind_duplicate for p in quarter) == 140 + 20 + 40
    with pytest.raises(ValueError):
        sqplan.choose_duplicates({"x": ["a"]}, fraction=1.5)


def test_priorities_are_data_and_can_be_changed():
    names, splits, refs = _icx_population(10, 2, 3, 4)
    plans, _ = sqplan.plan_imagecas_cases(
        names, splits, refs, priorities={sqplan.TIER_ICX_TEST: 999})
    assert plans[0].tier == sqplan.TIER_ICX_TEST and plans[0].priority == 999


def test_a_case_whose_place_in_the_queue_is_unknown_is_a_problem_not_a_guess():
    plans, problems = sqplan.plan_imagecas_cases(
        ["imagecas_0001", "imagecas_0002", "imagecas_0003", "scan_x"],
        {1: "test", 2: "train"}, ["imagecas_0001", "imagecas_0003"])
    assert [p.name for p in plans] == ["imagecas_0001"]
    text = "\n".join(problems)
    assert "imagecas_0002" in text and "no reference" in text
    assert "imagecas_0003" in text and "no train/val/test split" in text
    assert "scan_x" in text


def test_new_dataset_cases_want_two_reads_and_a_tag():
    plan = sqplan.plan_new_dataset_case("asoca_7", "asoca")
    assert plan.replicas == 2 and plan.dataset == "asoca"
    assert plan.tier == sqplan.TIER_NEW_DATASET
    assert sqplan.DEFAULT_PRIORITIES[sqplan.TIER_UNLABELLED] > plan.priority > \
        sqplan.DEFAULT_PRIORITIES[sqplan.TIER_ICX_TEST]
    assert plan.kind == sqplan.KIND_PAIRED
    assert sqplan.new_case_name("asoca", "Case 07.nii.gz") == "asoca_Case_07"
    assert sqplan.new_case_name("asoca", "asoca_3.nrrd") == "asoca_3"
    with pytest.raises(ValueError):
        sqplan.plan_new_dataset_case("x", "bad tag!")


def test_volume_suffixes_strip_whole_and_names_stay_folder_safe():
    strip = sqplan.strip_volume_suffix
    assert strip("cases/c0001.seg.nrrd") == "c0001"
    assert strip("c0001.PRELABEL.NII.GZ") == "c0001"
    assert strip("c0001.nii") == "c0001"
    assert strip("notes.txt") == "notes.txt"
    # Nothing usable left: a placeholder rather than an empty folder name.
    assert sqplan.new_case_name("asoca", "???.nii.gz") == "asoca_case"
    assert sqplan.pool_case_name("..nii.gz") == "case"
    assert sqplan.new_case_name("asoca", "-a b-.mha") == "asoca_a_b"
    assert sqplan.pool_case_name("A__B c.nhdr") == "A__B_c"


# ---------------------------------------------------------- prelabel rules


def _case(version="", tier=sqplan.TIER_ICX_TRAINVAL):
    return {"prelabelFileId": "f" if version else None, "prelabelVersion": version,
            "tier": tier}


def test_prelabel_attach_skip_and_refresh():
    d = sqplan.prelabel_decision
    assert d(_case(), "v1").action == sqplan.ATTACH
    assert d(_case("v1"), "v1").action == sqplan.SKIP
    assert d(_case("v1"), "v2").action == sqplan.REFRESH


def test_no_refresh_once_anybody_has_submitted_or_is_working():
    # D15: only on cases with no submissions yet.
    d = sqplan.prelabel_decision
    assert d(_case("v1"), "v2", submissions=1).action == sqplan.SKIP
    assert d(_case("v1"), "v2", working_assignments=1).action == sqplan.SKIP


def test_no_refresh_of_the_held_out_test_cases_unless_asked():
    # D16.
    d = sqplan.prelabel_decision
    case = _case("v1", tier=sqplan.TIER_ICX_TEST)
    assert d(case, "v2").action == sqplan.SKIP
    assert "D16" in d(case, "v2").reason
    assert d(case, "v2", include_test=True).action == sqplan.REFRESH
    # A first prelabel is still attached to a test case: it is not a refresh.
    assert d(_case(tier=sqplan.TIER_ICX_TEST), "v1").action == sqplan.ATTACH


@pytest.mark.parametrize("version", ["", " ", "a/b", "..", "x" * 65, "v 1"])
def test_bad_model_versions_are_refused(version):
    with pytest.raises(ValueError):
        sqplan.validate_model_version(version)


def test_good_model_versions():
    assert sqplan.validate_model_version(" icx14-v1 ") == "icx14-v1"
    assert sqplan.validate_model_version("icx14_ft300+2026.10") == "icx14_ft300+2026.10"


# -------------------------------------------------------------------- NIfTI


def _nifti_bytes(shape=(4, 5, 6), datatype=2, bitpix=8, spacing=(0.5, 0.5, 0.6),
                 order="<"):
    header = bytearray(348)
    struct.pack_into(order + "i", header, 0, 348)
    dims = [len(shape)] + list(shape) + [1] * (7 - len(shape))
    struct.pack_into(order + "8h", header, 40, *dims)
    struct.pack_into(order + "hh", header, 70, datatype, bitpix)
    struct.pack_into(order + "8f", header, 76, 1.0, *spacing, 0, 0, 0, 0)
    struct.pack_into(order + "f", header, 108, 352.0)
    header[344:348] = b"n+1\x00"
    n = 1
    for d in shape:
        n *= d
    return bytes(header) + b"\x00" * 4 + b"\x00" * n


def test_a_nifti_header_is_read_from_a_gzipped_stream_in_small_chunks():
    raw = gzip.compress(_nifti_bytes())
    chunks = [raw[i:i + 7] for i in range(0, len(raw), 7)]
    header = nifti.header_from_chunks(iter(chunks))
    assert header.shape3 == (4, 5, 6)
    assert header.spacing3 == pytest.approx((0.5, 0.5, 0.6))
    assert header.dtype_name == "uint8"
    assert nifti.check_prelabel_header(header) is None


def test_a_large_mostly_empty_label_volume_is_not_inflated_to_read_its_header():
    raw = gzip.compress(_nifti_bytes(shape=(512, 512, 200)))
    header = nifti.header_from_chunks(iter([raw]))
    assert header.shape3 == (512, 512, 200)


def test_big_endian_and_uncompressed_headers():
    header = nifti.header_from_chunks([_nifti_bytes(order=">")])
    assert header.shape3 == (4, 5, 6) and not header.little_endian


def test_prelabel_header_problems():
    assert "uint8" in nifti.check_prelabel_header(
        nifti.parse_header(_nifti_bytes(datatype=4, bitpix=16)))
    assert "3D" in nifti.check_prelabel_header(
        nifti.parse_header(_nifti_bytes(shape=(4, 5))))
    with pytest.raises(nifti.NiftiError):
        nifti.parse_header(b"\x00" * 348)


def test_same_grid():
    a = nifti.parse_header(_nifti_bytes())
    assert nifti.same_grid(a, nifti.parse_header(_nifti_bytes())) is None
    assert "shape" in nifti.same_grid(a, nifti.parse_header(_nifti_bytes(shape=(4, 5, 7))))
    assert "spacing" in nifti.same_grid(
        a, nifti.parse_header(_nifti_bytes(spacing=(0.5, 0.5, 0.8))))


def test_a_real_nibabel_file_reads_the_same(tmp_path):
    nib = pytest.importorskip("nibabel")
    np = pytest.importorskip("numpy")
    image = nib.Nifti1Image(np.zeros((7, 8, 9), dtype=np.uint8), np.diag([0.4, 0.4, 0.5, 1]))
    path = tmp_path / "p.nii.gz"
    nib.save(image, str(path))
    header = nifti.header_from_path(str(path))
    assert header.shape3 == (7, 8, 9)
    assert header.spacing3 == pytest.approx((0.4, 0.4, 0.5))
    assert nifti.check_prelabel_header(header) is None


# ------------------------------------------------------------------ scoring


def _tree(np):
    """A small volume in the project's classes: a block per class, side by side."""
    vol = np.zeros((40, 20, 20), dtype=np.uint8)
    for k in range(1, labels.N_CLASSES + 1):
        vol[2 * k:2 * k + 2, 5:12, 5:12] = k
    return vol


def test_a_perfect_read_scores_one_everywhere_and_raises_no_flag():
    np = pytest.importorskip("numpy")
    pytest.importorskip("scipy")
    ref = _tree(np)
    result = sq.score_labels(ref.copy(), ref, (0.5, 0.5, 0.5))
    assert result["mean_dice"] == 1.0
    assert result["presence_agreement"] == 1.0
    assert result["required_min_dice"] == 1.0
    for name in labels.NAMES:
        entry = result["per_structure"][name]
        assert entry["dice"] == 1.0 and entry["present_read"] and entry["present_ref"]
    assert sq.reference_flags(result, {"mean_dice_flag": 0.6,
                                       "required_dice_flag": 0.7}) == []


def test_a_wrongly_named_vessel_is_flagged_by_class_and_presence():
    np = pytest.importorskip("numpy")
    pytest.importorskip("scipy")
    ref = _tree(np)
    read = ref.copy()
    read[read == 3] = 2          # the LCx labelled LAD
    read[read == 1] = 0          # the LM missed
    result = sq.score_labels(read, ref, (0.5, 0.5, 0.5))
    assert result["per_structure"]["LCx"]["dice"] == 0.0
    assert result["per_structure"]["LM"]["present_read"] is False
    assert result["per_structure"]["LM"]["presence_agrees"] is False
    assert result["presence_agreement"] == pytest.approx(2 / 4, abs=1e-4)
    assert result["required_min_dice"] == 0.0
    reasons = sq.reference_flags(result, {"mean_dice_flag": 0.6, "required_dice_flag": 0.7})
    assert any("LCx Dice 0.00" in r for r in reasons)
    assert sq.reference_flags(result, {"class_dice_flags": {"LAD": 0.9}})[0].startswith("LAD")


def test_cropping_changes_no_number():
    np = pytest.importorskip("numpy")
    pytest.importorskip("scipy")
    from segtrain.metrics import agreement

    ref = np.zeros((60, 50, 50), dtype=np.uint8)
    ref[10:30, 10:20, 30:40] = 2
    ref[12:15, 22:30, 31:33] = 4
    read = np.roll(ref, 1, axis=0)
    full = agreement(read, ref, labels.NAMES, (0.5, 0.4, 0.4))
    cropped = sq.score_labels(read, ref, (0.5, 0.4, 0.4))
    for name in ("LAD", "RCA"):
        assert cropped["per_structure"][name]["dice"] == full["per_structure"][name]["dice"]
        assert cropped["per_structure"][name]["hd95"] == full["per_structure"][name]["hd95"]
    assert cropped["mean_dice"] == full["mean_dice"]


def test_empty_volumes_score_as_nothing_rather_than_nan():
    np = pytest.importorskip("numpy")
    pytest.importorskip("scipy")
    empty = np.zeros((5, 5, 5), dtype=np.uint8)
    result = sq.score_labels(empty, empty, (1, 1, 1))
    assert result["mean_dice"] is None and result["required_min_dice"] is None
    assert sq.reference_flags(result, {"mean_dice_flag": 0.6}) == []


def test_voxel_counts_and_headline():
    np = pytest.importorskip("numpy")
    counts = sq.voxel_counts(_tree(np))
    assert counts["LM"] == 2 * 7 * 7 and counts["RCA"] == 2 * 7 * 7
    assert set(counts) == set(labels.NAMES)
    assert sq.headline_dice({"reference": {"mean_dice": 0.8},
                             "duplicate": {"mean_dice": 0.5}}) == 0.8
    assert sq.headline_dice({"duplicate": {"mean_dice": 0.5}}) == 0.5
    assert sq.headline_dice(None) is None


def test_duplicate_and_error_flags():
    assert sq.duplicate_flags({"mean_dice": 0.4}, {"duplicate_mean_dice_flag": 0.6})
    assert not sq.duplicate_flags({"mean_dice": 0.7}, {"duplicate_mean_dice_flag": 0.6})
    assert "geometry" in sq.reference_flags({"error": "geometry_mismatch"}, {})[0]
    assert sq.reference_flags({"mean_dice": float("nan")}, {"mean_dice_flag": 0.6}) == []


def test_flags_and_headline_skip_anything_that_is_not_a_finite_number():
    """The scorer's guard is ``segqueue.policy.usable_score``: NaN, inf, None, a
    bool or a string never trips a flag and is never shown as the headline."""
    nan, inf = float("nan"), float("inf")
    assert sq.duplicate_flags(None, {"duplicate_mean_dice_flag": 0.6}) == []
    assert "other read" in sq.duplicate_flags({"error": "shape"}, {})[0]
    assert sq.duplicate_flags({"mean_dice": nan}, {"duplicate_mean_dice_flag": 0.6}) == []
    assert sq.duplicate_flags({"mean_dice": 0.4}, {"duplicate_mean_dice_flag": nan}) == []
    assert sq.reference_flags(None, {"mean_dice_flag": 0.6}) == []
    assert sq.reference_flags({"mean_dice": 0.1}, {"mean_dice_flag": "0.6"}) == []
    assert sq.reference_flags({"mean_dice": True}, {"mean_dice_flag": 2}) == []
    per = {"per_structure": {"LAD": {"dice": inf}}}
    assert sq.reference_flags(per, {"class_dice_flags": {"LAD": 0.9}}) == []
    per = {"per_structure": {"LAD": {"dice": 0.5}}}
    assert sq.reference_flags(per, {"class_dice_flags": {"LAD": nan}}) == []
    assert sq.headline_dice({"reference": {"mean_dice": nan},
                             "duplicate": {"mean_dice": 0.5}}) == 0.5
    assert sq.headline_dice({"reference": {"mean_dice": None},
                             "duplicate": {"mean_dice": inf}}) is None
    assert sq.headline_dice({}) is None


def test_required_min_dice_ignores_classes_with_no_dice():
    result = {"per_structure": {"LAD": {"dice": 0.9}, "LCx": {"dice": None},
                                "RCA": {"dice": 0.7}}}
    assert sq.required_min_dice(result) == 0.7
    assert sq.required_min_dice(result, required=["LCx"]) is None
    assert sq.required_min_dice({}) is None


# ------------------------------------------------------------- the pool (D23)


def test_pool_names_datasets_and_seed_names():
    from segqueue14 import plan

    name = "IDC-rider_lung_pet_ct__RIDER-2019259100__SS-Segment-30-75-BPM-0-625mm_659902_p06.nii.gz"
    case = plan.plan_pool_case(name, {"source": "IDC-rider_lung_pet_ct"})
    assert case.name == name[:-7] and case.dataset == "IDC-rider_lung_pet_ct"
    assert case.tier == plan.TIER_NEW_DATASET and case.replicas == 2
    assert not case.has_reference and case.split is None
    # No metadata: the part before the first "__" is the dataset.
    assert plan.pool_dataset("Kaggle-HeartSR__P06.nii.gz") == "Kaggle-HeartSR"
    assert plan.pool_dataset("odd name.nii.gz") == "pool"
    assert plan.pool_case_name("Set A__p 1.nii.gz") == "Set_A__p_1"
    assert (plan.seed_name_for("Figshare-23057000__PA0.nii.gz")
            == "Figshare-23057000__PA0__totalseg-coronary.nii.gz")


def test_pool_list_keeps_order_and_drops_comments_and_repeats():
    from segqueue14 import plan

    text = "# header\n\nb.nii.gz\na.nii.gz  # note\nb.nii.gz\n   \n"
    assert plan.read_include_list(text) == ["b.nii.gz", "a.nii.gz"]


def test_the_shipped_pool_list_is_the_675_volumes():
    from pathlib import Path

    from segqueue14 import plan

    path = Path(__file__).resolve().parents[1] / "configs" / "segqueue14" / "pool-2026-10.txt"
    names = plan.read_include_list(path.read_text())
    assert len(names) == 675 and len(set(names)) == 675
    assert all(n.endswith(".nii.gz") and "__" in n for n in names)
    assert not any(n.startswith(("ImageCAS", "PLOS-")) for n in names)


def test_the_seed_is_an_asset_annotators_and_reviewers_may_fetch():
    from segqueue14 import protocol

    assert protocol.ASSET_SEED in protocol.ASSET_KINDS
    assert protocol.ASSET_SEED in protocol.REVIEW_ASSET_KINDS
    assert protocol.ASSET_REFERENCE not in protocol.ASSET_KINDS
    assert protocol.SEED_SEGMENT_NAME.startswith("~")
    info = protocol.AssignmentInfo14(assignment_id="a", has_seed=True)
    assert protocol.AssignmentInfo14.from_dict(info.to_dict()).has_seed


def test_a_reopened_case_needs_protocol_19_and_old_info_still_parses():
    """#315: only a protocol-19 module may open or submit a reopened case; the new
    field is optional on the wire, so an older module's parser ignores it."""
    for sent in (None, "", 17, 18, "18"):
        with pytest.raises(protocol.ProtocolError) as info:
            protocol.check_reopen_reader(sent)
        assert info.value.code == protocol.ERR_UPDATE_TO_REVISE
        assert "Update SegQueue14 to open this case" in str(info.value)
    protocol.check_reopen_reader(19)
    protocol.check_reopen_reader("20")
    assert protocol.ASSET_OWN in protocol.ASSET_KINDS
    assert protocol.ASSET_OWN not in protocol.REVIEW_ASSET_KINDS
    info = protocol.AssignmentInfo14(assignment_id="a", case_id="c", case_name="n",
                                     state="assigned", start_from_own=True)
    assert info.to_dict()["startFromOwn"] is True
    assert protocol.AssignmentInfo14.from_dict(info.to_dict()).start_from_own is True
    data = info.to_dict()
    del data["startFromOwn"]
    assert protocol.AssignmentInfo14.from_dict(data).start_from_own is False


# ------------------------------------------- "My submissions" (protocol 20)


def test_recall_needs_a_protocol_20_server_and_module():
    assert protocol.RECALL_PROTOCOL == 20 < protocol.DEFECT_PROTOCOL == 21 \
        < PROTOCOL_VERSION == protocol.ACTIVITY_PROTOCOL == 22
    for old in (None, "", "x", 17, 18, 19, "19"):
        assert not protocol.supports_recall(old)
    assert protocol.supports_recall(20) and protocol.supports_recall("21")
    protocol.check_recall_client(20)
    for old in (None, 19, "18"):
        with pytest.raises(protocol.ProtocolError) as err:
            protocol.check_recall_client(old)
        assert err.value.code == protocol.ERR_UPDATE_TO_RECALL
        assert "Update SegQueue14" in str(err.value)


@pytest.mark.parametrize("state, kw, code", [
    ("submitted", {}, None),
    ("under_review", {}, None),                       # no reviewer holds it
    ("under_review", {"reviewer_claimed": True}, "recall_reviewing"),
    ("approved", {}, "recall_approved"),
    ("approved", {"benchmark": True, "holding_open": True}, "recall_approved"),
    ("submitted", {"benchmark": True}, "recall_benchmark"),
    ("submitted", {"holding_open": True}, "recall_holding"),
    ("under_review", {"reviewer_claimed": True, "holding_open": True}, "recall_reviewing"),
    ("assigned", {}, "recall_not_submitted"),
    ("released", {}, "recall_not_submitted"),
])
def test_one_rule_says_whether_and_why_a_read_can_be_recalled(state, kw, code):
    assert protocol.recall_blocker(state, **kw) == code
    if code:
        assert protocol.RECALL_MESSAGES[code] and protocol.RECALL_STATUS[code] in (403, 409)


def test_the_refusal_sentences_are_the_ones_the_lead_asked_for():
    assert protocol.RECALL_MESSAGES["recall_reviewing"].startswith(
        "A reviewer is looking at this case now")
    assert protocol.RECALL_MESSAGES["recall_holding"] == \
        "Finish or release your current case first."


def test_a_my_submissions_row_round_trips():
    row = protocol.MySubmission(assignment_id="a", case_id="c", case_name="n",
                                state="submitted", submitted_at=1.5, can_recall=False,
                                reason="why", reason_code="recall_holding")
    assert protocol.MySubmission.from_dict(row.to_dict()) == row
    assert protocol.MySubmission.from_dict({}).submitted_at is None
