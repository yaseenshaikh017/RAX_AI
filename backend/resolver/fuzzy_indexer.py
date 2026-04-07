"""
RAX Fuzzy Indexer
=================
Builds and maintains an in-memory index of apps, folders, and files
on the local machine. Uses rapidfuzz for sub-millisecond fuzzy matching.
The index is built at startup and refreshed lazily.
"""

from __future__ import annotations

import os
import glob
import time
from pathlib import Path
from dataclasses import dataclass, field
from typing import Optional

from rapidfuzz import fuzz, process

from core.constants import INDEX_SCAN_DIRS, MAX_INDEX_DEPTH
from core.logger import get_logger

logger = get_logger("Indexer")


@dataclass
class IndexEntry:
    """A single indexed target on the filesystem."""
    name: str               # Display name (e.g., "Google Chrome")
    path: str               # Full resolved path
    entry_type: str          # 'app', 'folder', 'file'
    priority: int = 0        # Higher = preferred in ties


@dataclass
class FuzzyIndexer:
    """
    Maintains an in-memory searchable index of macOS apps, folders, and files.
    Uses rapidfuzz for sub-millisecond matching.
    """

    entries: list[IndexEntry] = field(default_factory=list)
    _lookup: dict[str, IndexEntry] = field(default_factory=dict)

    def build_index(self) -> None:
        """Scan configured directories and build the full index."""
        start = time.perf_counter()
        self.entries.clear()
        self._lookup.clear()

        self._index_applications()
        self._index_directories()

        # Build lookup dict keyed by lowercase name
        for entry in self.entries:
            key = entry.name.lower()
            # Prefer higher priority entries when names collide
            if key not in self._lookup or entry.priority > self._lookup[key].priority:
                self._lookup[key] = entry

        elapsed = (time.perf_counter() - start) * 1000
        logger.info(
            f"Index built: {len(self.entries)} entries in {elapsed:.1f}ms",
            extra={"latency_ms": elapsed, "event_type": "index_built"},
        )

    def _index_applications(self) -> None:
        """Index all .app bundles in /Applications and /System/Applications."""
        app_dirs = ["/Applications", "/System/Applications"]
        for app_dir in app_dirs:
            app_path = Path(app_dir)
            if not app_path.exists():
                continue
            for item in app_path.iterdir():
                if item.suffix == ".app":
                    name = item.stem  # "Google Chrome" from "Google Chrome.app"
                    self.entries.append(
                        IndexEntry(
                            name=name,
                            path=str(item),
                            entry_type="app",
                            priority=10,  # Apps get highest priority
                        )
                    )
            # Also check subdirectories (Utilities, etc.)
            for sub in app_path.glob("*/*.app"):
                self.entries.append(
                    IndexEntry(
                        name=sub.stem,
                        path=str(sub),
                        entry_type="app",
                        priority=8,
                    )
                )

    def _index_directories(self) -> None:
        """Index folders and files in user-configured scan directories."""
        for scan_dir in INDEX_SCAN_DIRS:
            expanded = os.path.expanduser(scan_dir)
            base = Path(expanded)
            if not base.exists():
                continue

            # Index the directory itself
            self.entries.append(
                IndexEntry(
                    name=base.name,
                    path=str(base),
                    entry_type="folder",
                    priority=5,
                )
            )

            # Walk subdirectories up to depth limit
            self._walk_directory(base, depth=0)

    def _walk_directory(self, directory: Path, depth: int) -> None:
        """Recursively walk and index directory contents."""
        if depth >= MAX_INDEX_DEPTH:
            return
        try:
            for item in directory.iterdir():
                if item.name.startswith("."):
                    continue  # Skip hidden files/dirs
                if item.is_dir():
                    if item.suffix == ".app":
                        # .app bundles are applications, not folders
                        self.entries.append(
                            IndexEntry(
                                name=item.stem,
                                path=str(item),
                                entry_type="app",
                                priority=9,  # High priority, just below /Applications
                            )
                        )
                    else:
                        self.entries.append(
                            IndexEntry(
                                name=item.name,
                                path=str(item),
                                entry_type="folder",
                                priority=4 - depth,  # Shallower = higher priority
                            )
                        )
                        self._walk_directory(item, depth + 1)
                elif item.is_file():
                    self.entries.append(
                        IndexEntry(
                            name=item.name,
                            path=str(item),
                            entry_type="file",
                            priority=2 - depth,
                        )
                    )
        except PermissionError:
            pass  # Skip unreadable directories

    def search(
        self,
        query: str,
        limit: int = 5,
        entry_type: Optional[str] = None,
    ) -> list[tuple[IndexEntry, float]]:
        """
        Fuzzy search the index and return ranked results.

        Args:
            query: The user's search string.
            limit: Max results to return.
            entry_type: Optional filter ('app', 'file', 'folder').

        Returns:
            List of (IndexEntry, score) tuples sorted by score descending.
        """
        if not self.entries:
            return []

        # Filter by type if requested
        candidates = self.entries
        if entry_type:
            candidates = [e for e in candidates if e.entry_type == entry_type]

        if not candidates:
            return []

        # Build search corpus as (name, index)
        names = [e.name for e in candidates]

        results = process.extract(
            query,
            names,
            scorer=fuzz.WRatio,
            limit=limit,
        )

        matched: list[tuple[IndexEntry, float]] = []
        for name, score, idx in results:
            entry = candidates[idx]
            # Boost score based on entry priority
            boosted = min(score + entry.priority * 1.5, 100.0)
            matched.append((entry, boosted))

        # Sort by boosted score descending
        matched.sort(key=lambda x: x[1], reverse=True)
        return matched

    def exact_lookup(self, name: str) -> Optional[IndexEntry]:
        """O(1) exact match lookup by name."""
        return self._lookup.get(name.lower())


# Singleton
indexer = FuzzyIndexer()
