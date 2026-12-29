"""Offline tests for the catalogue-only release train script."""
from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location(
    "catalogue_release", REPO / "scripts" / "catalogue-release.py")
train = importlib.util.module_from_spec(spec)
sys.modules["catalogue_release"] = train
spec.loader.exec_module(train)


def test_next_patch():
    assert train.next_patch("2.0.2") == "2.0.3"
    assert train.next_patch("2.9.9") == "2.9.10"


def test_summarise_added_removed_and_counts():
    old = {"personal": ("a",), "team": ("a", "b"), "unlisted": (),
           "media": (("img", "image", ("team",), ("global",)),)}
    new = {"personal": ("a", "c"), "team": ("a", "c"), "unlisted": (),
           "media": (("img", "image", ("team",), ("global",)),
                     ("vid", "video", ("team",), ("global",)))}
    summary = train.summarise(old, new)
    assert summary["added"] == ["c", "vid"]
    assert summary["removed"] == ["b"]
    assert summary["personal"] == (1, 2)
    assert summary["team"] == (2, 2)
    assert summary["media"] == (1, 2)


def test_changelog_entry_names_the_move():
    entry = train.changelog_entry(
        "2.0.3",
        {"added": ["qwen-new"], "removed": [], "personal": (15, 16),
         "team": (23, 24), "media": (14, 14)},
        "2026-12-19")
    assert entry.startswith("## 2.0.3 (2026-12-19)")
    assert "`qwen-new`" in entry
    assert "Personal 15 to 16" in entry


def test_allowlist_covers_only_catalogue_surfaces():
    for name in train.ALLOWLIST:
        assert not name.endswith("__init__.py"), name
    assert "alibaba-token-plan/fallback_models.py" in train.ALLOWLIST
    assert "scripts/catalogue-release.py" not in train.ALLOWLIST


def test_dry_run_writes_nothing(tmp_path):
    fallback = tmp_path / "fallback_models.py"
    fallback.write_text(
        (REPO / "alibaba-token-plan" / "fallback_models.py").read_text())
    before = subprocess.run(["git", "-C", str(REPO), "status", "--porcelain"],
                            capture_output=True, text=True, check=True).stdout
    result = subprocess.run(
        [sys.executable, str(REPO / "scripts" / "catalogue-release.py"),
         "--fallback", str(fallback)],
        capture_output=True, text=True)
    after = subprocess.run(["git", "-C", str(REPO), "status", "--porcelain"],
                           capture_output=True, text=True, check=True).stdout
    # In a dirty contributor tree the train refuses by design; either way a
    # dry-run must not write.
    assert before == after
    if result.returncode == 0:
        assert "dry-run: no files written" in result.stdout
    else:
        assert "refusing to mix feature work" in result.stderr + result.stdout
