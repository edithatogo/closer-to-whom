import importlib.util
from pathlib import Path

_SPEC = importlib.util.spec_from_file_location(
    "inspect_stats_nz_structure",
    Path(__file__).parents[2] / "scripts" / "inspect_stats_nz_structure.py",
)
assert _SPEC and _SPEC.loader
_MODULE = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_MODULE)
inspect_structure = _MODULE.inspect_structure
_FIXTURE = Path(__file__).parents[1] / "fixtures" / "stats-nz-structure.xml"


def test_inspect_structure_preserves_code_lists_and_labels() -> None:
    result = inspect_structure(_FIXTURE)
    assert result["codelist_count"] == 1
    assert result["codelists"][0]["codes"] == [
        {"id": "A1", "names": ["Example"]},
        {"id": "TOTAL", "names": ["Total"]},
    ]
    assert result["area_leaf_code_ids"] == ["A1"]
    assert result["area_sa2_code_ids"] == []
