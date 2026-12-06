"""Tests for compressed project backup and recovery."""
from __future__ import annotations

from datetime import timedelta
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZIP_DEFLATED, ZipFile

from project_backups import (
    BACKUP_FORMAT,
    BACKUP_VERSION,
    _content_digest,
    create_project_backup,
    project_backup_directory,
    restore_project_backup,
)


class ProjectBackupTests(unittest.TestCase):
    """Comprueba que los archivos de respaldo se puedan recuperar sin riesgos."""

    def test_json_backup_restores_previous_version_without_overwriting_source(self) -> None:
        """Restaura una versión JSON y deja intacto el proyecto actual."""
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory) / "proyecto.json"
            original = {"title": "Original", "items": []}
            project.write_text(json.dumps(original), encoding="utf-8")
            backup = create_project_backup(project)

            project.write_text(
                json.dumps({"title": "Actual", "items": []}), encoding="utf-8"
            )
            restored = restore_project_backup(backup)

            self.assertEqual(restored.parent, Path(directory))
            self.assertEqual(json.loads(restored.read_text(encoding="utf-8")), original)
            self.assertEqual(
                json.loads(project.read_text(encoding="utf-8"))["title"], "Actual"
            )
            self.assertTrue(backup.is_file())

    def test_collaborative_backup_restores_project_files_but_not_presence(self) -> None:
        """Restaura manifiesto y entidades, sin incluir presencia temporal."""
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory) / "obra"
            project.mkdir()
            (project / "proyecto.json").write_text(
                json.dumps({"format": "gestor-de-proyectos-colaborativo"}),
                encoding="utf-8",
            )
            items = project / "partidas"
            items.mkdir()
            entity = items / "part_01.json"
            entity.write_text('{"summary": "Original"}', encoding="utf-8")
            presence = project / "presencia"
            presence.mkdir()
            (presence / "session.json").write_text("{}", encoding="utf-8")

            backup = create_project_backup(project)
            entity.write_text('{"summary": "Actual"}', encoding="utf-8")
            restored = restore_project_backup(backup)

            self.assertEqual(
                json.loads((restored / "partidas" / "part_01.json").read_text(
                    encoding="utf-8"
                ))["summary"],
                "Original",
            )
            self.assertFalse((restored / "presencia").exists())
            self.assertEqual(
                json.loads(entity.read_text(encoding="utf-8"))["summary"], "Actual"
            )

    def test_restore_rejects_archive_paths_outside_the_project(self) -> None:
        """Impide que un ZIP modificado escriba fuera de la carpeta de recuperación."""
        with tempfile.TemporaryDirectory() as directory:
            archive_path = Path(directory) / "malicious.zip"
            payload = b'{"items": []}'
            entries = {"proyecto.json": hashlib.sha256(payload).hexdigest()}
            metadata = {
                "format": BACKUP_FORMAT,
                "version": BACKUP_VERSION,
                "kind": "file",
                "project_name": "proyecto.json",
                "created_at": "2026-01-01T00:00:00+00:00",
                "content_sha256": _content_digest(entries),
                "entries": entries,
            }
            with ZipFile(archive_path, "w", compression=ZIP_DEFLATED) as archive:
                archive.writestr(
                    "backup.json", json.dumps(metadata, ensure_ascii=False)
                )
                archive.writestr("snapshot/../fuera.json", payload)

            with self.assertRaisesRegex(ValueError, "ruta fuera del proyecto"):
                restore_project_backup(archive_path)
            self.assertFalse((Path(directory).parent / "fuera.json").exists())

    def test_recent_backup_is_reused_during_the_backup_interval(self) -> None:
        """Respeta el intervalo y evita ZIP repetidos durante guardados cercanos."""
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory) / "proyecto.json"
            project.write_text('{"items": []}', encoding="utf-8")

            first = create_project_backup(project)
            project.write_text('{"items": [{"code": "P1"}]}', encoding="utf-8")
            second = create_project_backup(project)

            self.assertEqual(first, second)
            self.assertEqual(
                len(list(project_backup_directory(project).glob("backup_*.zip"))),
                1,
            )

    def test_changed_project_gets_a_new_backup_after_the_interval(self) -> None:
        """Crea una nueva versión cuando ya ha vencido el intervalo."""
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory) / "proyecto.json"
            project.write_text('{"items": []}', encoding="utf-8")
            first = create_project_backup(project)
            project.write_text('{"items": [{"code": "P1"}]}', encoding="utf-8")

            with patch("project_backups.BACKUP_INTERVAL", timedelta(0)):
                second = create_project_backup(project)

            self.assertNotEqual(first, second)


if __name__ == "__main__":
    unittest.main()
