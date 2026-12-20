from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
INPUT_CHECK = ["run", "python", "scripts/restore_scientific_inputs.py", "--check"]
REPORT_CHECK = ["run", "python", "scripts/check_national_scientific_outputs.py"]


@pytest.fixture
def run_contracts(tmp_path):
    runner = tmp_path / "record-uv"
    log = tmp_path / "commands.jsonl"
    runner.write_text(
        f"#!{sys.executable}\n"
        + textwrap.dedent(
            """
            import json
            import os
            import sys
            from pathlib import Path

            path = Path(os.environ["CTW_GATE_LOG"])
            previous = [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
            command = sys.argv[1:]
            with path.open("a") as stream:
                stream.write(json.dumps(command) + "\\n")
            stage = os.environ["CTW_GATE_FAILURE"]
            if stage == "input" and command == ["run", "python", "scripts/restore_scientific_inputs.py", "--check"]:
                raise SystemExit(17)
            if stage == "report" and command == ["run", "python", "scripts/check_national_scientific_outputs.py"]:
                if any(any(part.startswith("scripts/materialize_") for part in call) for call in previous):
                    raise SystemExit(18)
            """
        ),
        encoding="utf-8",
    )
    runner.chmod(0o700)

    def run(failure: str):
        environment = {
            **os.environ,
            "CTW_GATE_LOG": str(log),
            "CTW_GATE_FAILURE": failure,
        }
        result = subprocess.run(
            ["make", "contracts", f"UV={runner}"],
            cwd=ROOT,
            env=environment,
            text=True,
            capture_output=True,
            check=False,
            timeout=30,
        )
        return result, [json.loads(line) for line in log.read_text().splitlines()]

    return run


def test_failed_input_identity_stops_make_before_report_writes(run_contracts):
    result, calls = run_contracts("input")
    assert result.returncode != 0
    assert calls[-1] == INPUT_CHECK
    assert not any(any(part.startswith("scripts/materialize_") for part in call) for call in calls)
    assert not any("scripts/build_publication_licence_receipt.py" in call for call in calls)


def test_invalid_regenerated_reports_fail_the_actual_make_sequence(run_contracts):
    result, calls = run_contracts("report")
    assert result.returncode != 0
    assert calls.count(REPORT_CHECK) == 2
    assert calls[-1] == REPORT_CHECK
    generated = [
        call for call in calls if any(part.startswith("scripts/materialize_") for part in call)
    ]
    assert len(generated) == 5
    assert "scripts/materialize_optimisation_comparison.py" in generated[-1]
    assert calls.index(INPUT_CHECK) < calls.index(generated[0])
