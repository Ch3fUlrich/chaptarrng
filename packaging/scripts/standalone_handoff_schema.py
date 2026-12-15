"""Read the expected native database schema from the candidate source checkout."""

import re
from pathlib import Path


def expected_candidate_schema(repository: Path) -> int:
    migration_dir = repository / "src/NzbDrone.Core/Datastore/Migration"
    versions = [
        int(version)
        for source in migration_dir.glob("*.cs")
        for version in re.findall(r"^\s*\[Migration\((\d+)\)\]", source.read_text(encoding="utf-8-sig"), re.MULTILINE)
    ]
    if not versions:
        raise RuntimeError(f"No native migrations found in {migration_dir}")
    return max(versions)
