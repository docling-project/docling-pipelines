# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Branch tests for the filesystem source adapter: size and extension filters, broken archives,
file-reference binding, connection checks and relative source ids."""

import asyncio
import errno
import re
import zipfile
from pathlib import Path

import pytest

from docpipe.core.operators.ingest.adapters.outbound.sources.filesystem.adapter import FilesystemSourceAdapter
from docpipe.core.operators.ingest.adapters.outbound.sources.filesystem.config import FilesystemSourceConfig

ONE_MB = 1024 * 1024


async def _collect(generator):
    """Collect an async generator into a list."""
    return [item async for item in generator]


def _fetch(config: FilesystemSourceConfig) -> list:
    """Run fetch_documents to completion."""
    return asyncio.run(_collect(FilesystemSourceAdapter().fetch_documents(config)))


class TestFetchDocuments:
    """fetch_documents size and extension filters and broken archives."""

    def test_single_file_within_the_size_limit_is_yielded(self, tmp_path):
        """A single-file root below max_file_size_mb is yielded."""
        file_path = tmp_path / "small.txt"
        file_path.write_text("hello")

        docs = _fetch(FilesystemSourceConfig(paths=[str(file_path)], max_file_size_mb=1))

        assert [(doc.name, doc.size) for doc in docs] == [("small.txt", 5)]

    def test_archive_entries_are_filtered_by_extension_and_size(self, tmp_path):
        """Archive entries with another extension or above max_file_size_mb are left out."""
        archive_path = tmp_path / "bundle.zip"
        with zipfile.ZipFile(archive_path, mode="w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("keep.txt", b"keep")
            archive.writestr("other.pdf", b"%PDF")
            archive.writestr("exactly-limit.txt", b"\0" * ONE_MB)
            archive.writestr("too-big.txt", b"\0" * (ONE_MB + 1))

        docs = _fetch(FilesystemSourceConfig(paths=[str(archive_path)], file_extensions=[".txt"], max_file_size_mb=1))

        assert sorted(doc.name for doc in docs) == ["exactly-limit.txt", "keep.txt"]

    def test_broken_single_file_archive_raises(self, tmp_path, capsys):
        """A single-file root that is not a readable archive stops the fetch with the archive error."""
        archive_path = tmp_path / "broken.zip"
        archive_path.write_bytes(b"not a zip file")

        with pytest.raises(zipfile.BadZipFile):
            _fetch(FilesystemSourceConfig(paths=[str(archive_path)]))

        assert f"Error processing file {archive_path}" in capsys.readouterr().out

    def test_broken_archive_in_a_directory_is_skipped(self, tmp_path, capsys):
        """In directory mode a broken archive is reported and skipped; the other files are still yielded."""
        (tmp_path / "broken.zip").write_bytes(b"not a zip file")
        (tmp_path / "good.txt").write_text("hello")

        docs = _fetch(FilesystemSourceConfig(paths=[str(tmp_path)]))

        assert [doc.name for doc in docs] == ["good.txt"]
        assert f"Error processing file {tmp_path / 'broken.zip'}" in capsys.readouterr().out


class TestBindFileReference:
    """bind_file_reference points the provider config at one existing file."""

    def test_readable_file_replaces_the_configured_paths(self, tmp_path):
        """An existing file becomes the only path, in its resolved form."""
        file_path = tmp_path / "doc.txt"
        file_path.write_text("hello")
        provider_config = {"paths": [str(tmp_path)], "recursive": True}

        FilesystemSourceAdapter.bind_file_reference(provider_config=provider_config, file_reference=str(file_path))

        assert provider_config == {"paths": [str(file_path.resolve())], "recursive": True}

    def test_missing_file_is_rejected(self, tmp_path):
        """A reference to a file that does not exist raises ValueError and leaves the config unchanged."""
        missing = str(tmp_path / "missing.txt")
        provider_config = {"paths": [str(tmp_path)]}

        with pytest.raises(ValueError, match=re.escape(f"File reference does not exist: {missing}")) as exc_info:
            FilesystemSourceAdapter.bind_file_reference(provider_config=provider_config, file_reference=missing)

        assert isinstance(exc_info.value.__cause__, OSError)
        assert provider_config == {"paths": [str(tmp_path)]}

    def test_directory_is_rejected(self, tmp_path):
        """A reference to a directory raises ValueError and leaves the config unchanged."""
        provider_config = {"paths": [str(tmp_path)]}

        with pytest.raises(ValueError, match=re.escape(f"File reference is not a readable regular file: {tmp_path}")):
            FilesystemSourceAdapter.bind_file_reference(provider_config=provider_config, file_reference=str(tmp_path))

        assert provider_config == {"paths": [str(tmp_path)]}


class TestTestConnection:
    """test_connection for file roots and unexpected I/O errors."""

    def test_file_and_directory_roots_connect(self, tmp_path):
        """A regular file root and a directory root both pass and are listed in the message."""
        file_path = tmp_path / "doc.txt"
        file_path.write_text("hello")
        config = FilesystemSourceConfig(paths=[str(file_path), str(tmp_path)])

        ok, message = asyncio.run(FilesystemSourceAdapter().test_connection(config))

        assert (ok, message) == (True, f"Successfully connected to {file_path}, {tmp_path}")

    def test_unexpected_io_error_is_reported(self, tmp_path, monkeypatch):
        """An I/O error other than PermissionError while listing a directory is reported as a failed test."""
        config = FilesystemSourceConfig(paths=[str(tmp_path)])

        def failing_iterdir(self):
            raise OSError(errno.EIO, "Input/output error")

        monkeypatch.setattr(Path, "iterdir", failing_iterdir)

        ok, message = asyncio.run(FilesystemSourceAdapter().test_connection(config))

        assert ok is False
        assert message.startswith("Connection test failed: ")
        assert "Input/output error" in message


class TestFetchBinaryContent:
    """fetch_binary_content for a relative source id without configured paths."""

    def test_relative_source_id_without_paths_is_read_from_the_working_directory(self, tmp_path, monkeypatch):
        """With no paths in the provider config a relative id resolves against the current directory."""
        (tmp_path / "doc.txt").write_bytes(b"hello")
        monkeypatch.chdir(tmp_path)

        content = FilesystemSourceAdapter().fetch_binary_content(source_id="doc.txt", provider_config={})

        assert content == b"hello"
