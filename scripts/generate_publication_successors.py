#!/usr/bin/env python3
"""Generate current publication pointers while preserving the frozen ecosystem audit."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
STANDARDS = "https://github.com/edithatogo/repository-standards"


def render(root: Path) -> dict[Path, str]:
    """Render the additive successor view from current registry annotations."""
    registry = yaml.safe_load((root / "ecosystem/github-repositories.yaml").read_text())
    pipelines = yaml.safe_load((root / "ecosystem/pipelines.yaml").read_text())["pipelines"]
    successors: list[dict[str, Any]] = []
    for item in registry["repositories"]:
        if "successor" not in item:
            continue
        successor = item["successor"]
        if (
            successor["repository"] != STANDARDS
            or successor["path"] not in {"publishing/arxiv-latex", "publishing/project-pages"}
            or successor["receipt_state"] not in {"awaiting_central_main", "received_on_main"}
            or not re.fullmatch(r"[0-9a-f]{40}", successor["revision"])
            or not re.fullmatch(r"[0-9a-f]{40}", successor["source_revision"])
        ):
            raise ValueError(f"Invalid immutable publication successor: {item['name']}")
        memberships = [p["id"] for p in pipelines if item["name"] in p["repositories"]]
        if not memberships:
            raise ValueError(f"Successor has no bounded pipeline: {item['name']}")
        successors.append(
            {
                "historical_name": item["name"],
                "historical_repository": item["repository"],
                "dependency_policy": item["dependency_policy"],
                "pipelines": memberships,
                **successor,
                "component_url": (
                    f"{successor['repository']}/tree/{successor['revision']}/{successor['path']}"
                ),
            }
        )
    receipt = {
        "schema_version": "1.0.0",
        "snapshot_date": registry["snapshot_date"],
        "claim_boundary": (
            "Optional publication discovery only. No external code is cloned, imported or executed; "
            "licences and publication authority remain separate. Original snapshot identities, "
            "counts and release/github-ecosystem-audit.json are historical evidence."
        ),
        "successors": successors,
    }
    lines = [
        "<!-- GENERATED — DO NOT EDIT; run `make generate`. -->",
        "# Current publication successors",
        "",
        "The frozen ecosystem snapshot retains the original repository identities. For optional",
        "publication reuse, follow these maintained component pointers. Each immutable revision",
        "has an explicit reception state; a candidate is not evidence of central main reception.",
        "",
        "| Snapshot identity | Current component | Reception state | Source revision |",
        "| --- | --- | --- | --- |",
    ]
    lines.extend(
        f"| `{s['historical_name']}` | [{s['path']}]({s['component_url']}) | "
        f"`{s['receipt_state']}` | `{s['source_revision']}` |"
        for s in successors
    )
    lines.extend(
        [
            "",
            "The JSON companion is `release/publication-successors.json`. Its registry annotations",
            "also record observation dates and bounded pipeline memberships. The original",
            "`release/github-ecosystem-audit.json` remains an unchanged snapshot, with its original",
            "repository counts and classifications.",
            "",
            "No external component becomes a required runtime dependency. Inspect the destination's",
            "licence scope and current verification evidence before reuse. Consolidation does not",
            "grant manuscript rights, change the policy model, publish a site or submit a paper.",
            "",
        ]
    )
    return {
        root / "docs/publication-successors.md": "\n".join(lines),
        root / "release/publication-successors.json": json.dumps(receipt, indent=2) + "\n",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="fail on generated-file drift")
    args = parser.parse_args()
    outputs = render(ROOT)
    if args.check:
        drift = [
            str(p.relative_to(ROOT))
            for p, text in outputs.items()
            if not p.exists() or p.read_text() != text
        ]
        if drift:
            print(f"Publication successor drift: {', '.join(drift)}; run make generate.")
            return 1
        print("Publication successor guide and receipt are current.")
    else:
        for path, text in outputs.items():
            path.write_text(text)
        print("Generated publication successor guide and receipt.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
