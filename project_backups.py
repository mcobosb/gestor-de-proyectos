"""Versioned compressed backups for standalone and collaborative projects."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import stat
import tempfile
import zlib
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile


BACKUP_FORMAT = "gestor-de-proyectos-backup"
BACKUP_VERSION = 1
BACKUP_RETENTION = 20
BACKUP_INTERVAL = timedelta(minutes=15)
BACKUP_METADATA = "backup.json"
_CHUNK_SIZE = 1024 * 1024


def project_backup_directory(source: Path) -> Path:
    """Devuelve la carpeta adyacente de copias para un archivo o proyecto."""
    project = source.resolve()
    return project.parent / f".{project.name}.backups"


def _snapshot_files(source: Path, kind: str) -> list[tuple[Path, str]]:
    """Enumera los archivos persistentes con sus rutas internas al ZIP."""
    if kind == "file":
        if source.suffix.casefold() != ".json":
            raise ValueError("El archivo de proyecto debe tener extensión .json.")
        return [(source, source.name)]

    manifest = source / "proyecto.json"
    if not manifest.is_file():
        raise ValueError("La carpeta no contiene el manifiesto proyecto.json.")
    files = []
    for path in sorted(source.rglob("*")):
        relative = path.relative_to(source)
        if "presencia" in relative.parts or path.suffix.casefold() in {".tmp", ".lock"}:
            continue
        if path.is_symlink():
            raise ValueError(f"No se puede copiar el enlace simbólico: {relative}.")
        if path.is_file():
            files.append((path, relative.as_posix()))
    if not files:
        raise ValueError("El proyecto no contiene archivos para respaldar.")
    return files


def _file_digest(path: Path) -> str:
    """Calcula el SHA-256 de un archivo sin cargarlo entero en memoria."""
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(_CHUNK_SIZE), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _content_digest(entries: dict[str, str]) -> str:
    """Calcula un identificador estable a partir de las rutas y contenidos."""
    digest = hashlib.sha256()
    for name, file_hash in sorted(entries.items()):
        digest.update(name.encode("utf-8"))
        digest.update(b"\0")
        digest.update(file_hash.encode("ascii"))
        digest.update(b"\n")
    return digest.hexdigest()


def _read_backup_metadata(archive: ZipFile) -> dict:
    """Lee y valida los metadatos de un archivo de copia."""
    try:
        metadata = json.loads(archive.read(BACKUP_METADATA).decode("utf-8"))
    except (KeyError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("La copia no contiene metadatos válidos.") from exc
    if (
        not isinstance(metadata, dict)
        or metadata.get("format") != BACKUP_FORMAT
        or metadata.get("version") != BACKUP_VERSION
        or metadata.get("kind") not in {"file", "directory"}
        or not isinstance(metadata.get("project_name"), str)
        or not isinstance(metadata.get("entries"), dict)
        or not isinstance(metadata.get("content_sha256"), str)
        or not isinstance(metadata.get("created_at"), str)
    ):
        raise ValueError("El formato de la copia de seguridad no es compatible.")
    try:
        created_at = datetime.fromisoformat(metadata["created_at"])
    except ValueError as exc:
        raise ValueError("La fecha de la copia de seguridad no es válida.") from exc
    if created_at.tzinfo is None:
        raise ValueError("La fecha de la copia de seguridad no incluye zona horaria.")
    project_name = metadata["project_name"]
    invalid_name_characters = ("/", "\\", "\0", ":", "<", ">", '"', "|", "?", "*")
    if not project_name or project_name in {".", ".."} or any(
        character in project_name for character in invalid_name_characters
    ):
        raise ValueError("El nombre del proyecto en la copia no es válido.")
    entries = metadata["entries"]
    if not entries or any(
        not isinstance(name, str)
        or not isinstance(file_hash, str)
        or len(file_hash) != 64
        or any(character not in "0123456789abcdef" for character in file_hash)
        for name, file_hash in entries.items()
    ):
        raise ValueError("La lista de archivos de la copia no es válida.")
    if _content_digest(entries) != metadata["content_sha256"]:
        raise ValueError("La copia tiene un índice de contenidos dañado.")
    return metadata


def create_project_backup(source: Path) -> Path:
    """Crea copias cada 15 minutos y conserva las 20 últimas versiones."""
    project = source.resolve()
    kind = "directory" if project.is_dir() else "file"
    if not project.exists():
        raise FileNotFoundError(project)
    backup_directory = project_backup_directory(project)
    backup_directory.mkdir(parents=True, exist_ok=True)
    existing = sorted(backup_directory.glob("backup_*.zip"), reverse=True)
    previous = {}
    if existing:
        try:
            with ZipFile(existing[0]) as archive:
                previous = _read_backup_metadata(archive)
        except (BadZipFile, OSError, ValueError):
            previous = {}
        if (
            previous.get("kind") != kind
            or previous.get("project_name") != project.name
        ):
            previous = {}

    now = datetime.now(timezone.utc)
    if previous:
        last_backup = datetime.fromisoformat(previous["created_at"])
        if now - last_backup < BACKUP_INTERVAL:
            return existing[0]

    files = _snapshot_files(project, kind)
    file_hashes = {
        relative: _file_digest(path)
        for path, relative in files
    }
    content_hash = _content_digest(file_hashes)
    if previous.get("content_sha256") == content_hash:
        return existing[0]

    timestamp = now.strftime("%Y%m%dT%H%M%S.%fZ")
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            dir=backup_directory,
            prefix=".backup_",
            suffix=".tmp",
            delete=False,
        ) as handle:
            temporary = Path(handle.name)
        with ZipFile(temporary, "w", compression=ZIP_DEFLATED) as archive:
            for path, relative in files:
                archive_name = (
                    f"snapshot/{project.name}/{relative}"
                    if kind == "directory"
                    else f"snapshot/{relative}"
                )
                digest = hashlib.sha256()
                with path.open("rb") as source_file, archive.open(archive_name, "w") as target:
                    for chunk in iter(lambda: source_file.read(_CHUNK_SIZE), b""):
                        target.write(chunk)
                        digest.update(chunk)
                if digest.hexdigest() != file_hashes[relative]:
                    raise ValueError(f"El archivo cambió durante la copia: {relative}.")
            metadata = {
                "format": BACKUP_FORMAT,
                "version": BACKUP_VERSION,
                "kind": kind,
                "project_name": project.name,
                "created_at": datetime.now(timezone.utc).isoformat(),
                "content_sha256": content_hash,
                "entries": file_hashes,
            }
            archive.writestr(
                BACKUP_METADATA,
                json.dumps(metadata, ensure_ascii=False, indent=2),
            )
        target_path = backup_directory / f"backup_{timestamp}_{content_hash}.zip"
        os.replace(temporary, target_path)
        temporary = None
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)

    backups = sorted(backup_directory.glob("backup_*.zip"), reverse=True)
    for expired in backups[BACKUP_RETENTION:]:
        expired.unlink()
    return target_path


def _safe_snapshot_name(name: str, project_name: str, kind: str) -> str:
    """Valida la ruta de un miembro y devuelve su ruta relativa al destino."""
    if "\\" in name:
        raise ValueError("La copia contiene una ruta no válida.")
    relative = PurePosixPath(name)
    if relative.is_absolute() or ".." in relative.parts or not relative.parts:
        raise ValueError("La copia contiene una ruta fuera del proyecto.")
    if any(
        part.rstrip(" .") != part
        or any(character in part for character in (":", "<", ">", '"', "|", "?", "*"))
        for part in relative.parts
    ):
        raise ValueError("La copia contiene un nombre de archivo no válido.")
    if kind == "file":
        if relative.parts[0] != "snapshot" or len(relative.parts) != 2:
            raise ValueError("La copia contiene una ruta no válida.")
        return relative.parts[1]
    if (
        len(relative.parts) < 3
        or relative.parts[0] != "snapshot"
        or relative.parts[1] != project_name
    ):
        raise ValueError("La copia contiene una ruta no válida.")
    return PurePosixPath(*relative.parts[2:]).as_posix()


def _restored_target(archive_path: Path, metadata: dict) -> Path:
    """Elige un destino nuevo sin sobrescribir el proyecto original."""
    project_name = metadata["project_name"]
    archive_directory = archive_path.resolve().parent
    expected_backup_directory = f".{project_name}.backups"
    parent = (
        archive_directory.parent
        if archive_directory.name == expected_backup_directory
        else archive_directory
    )
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    if metadata["kind"] == "file":
        stem = Path(project_name).stem
        base = parent / f"{stem}_restaurado_{timestamp}.json"
    else:
        base = parent / f"{project_name}_restaurado_{timestamp}"
    target = base
    suffix = 1
    while target.exists():
        target = (
            base.with_name(f"{base.stem}_{suffix}{base.suffix}")
            if metadata["kind"] == "file"
            else base.with_name(f"{base.name}_{suffix}")
        )
        suffix += 1
    return target


def restore_project_backup(archive_path: Path) -> Path:
    """Restaura una copia verificada en una ruta nueva, sin tocar el original."""
    archive_path = archive_path.resolve()
    try:
        with ZipFile(archive_path) as archive:
            metadata = _read_backup_metadata(archive)
            kind = metadata["kind"]
            project_name = metadata["project_name"]
            entries = metadata["entries"]
            expected_members = {BACKUP_METADATA}
            target_names = {}
            for member in archive.infolist():
                if member.filename == BACKUP_METADATA:
                    continue
                relative = _safe_snapshot_name(member.filename, project_name, kind)
                if relative in target_names or relative not in entries:
                    raise ValueError("La copia contiene archivos duplicados o inesperados.")
                if stat.S_ISLNK(member.external_attr >> 16):
                    raise ValueError("La copia contiene un enlace simbólico.")
                target_names[relative] = member
                expected_members.add(member.filename)
            if (
                len(archive.infolist()) != len(expected_members)
                or set(archive.namelist()) != expected_members
                or set(target_names) != set(entries)
            ):
                raise ValueError("La copia está incompleta o contiene archivos inesperados.")
            if kind == "file" and (
                len(entries) != 1
                or project_name not in entries
                or Path(project_name).suffix.casefold() != ".json"
            ):
                raise ValueError("La copia de proyecto JSON no es válida.")
            if kind == "directory" and "proyecto.json" not in entries:
                raise ValueError("La copia colaborativa no contiene proyecto.json.")

            target = _restored_target(archive_path, metadata)
            parent = target.parent
            parent.mkdir(parents=True, exist_ok=True)
            if kind == "file":
                member = target_names[project_name]
                digest = hashlib.sha256()
                temporary: Path | None = None
                try:
                    with tempfile.NamedTemporaryFile(
                        dir=parent, prefix=f".{target.name}.", suffix=".tmp", delete=False
                    ) as output, archive.open(member) as source_file:
                        temporary = Path(output.name)
                        for chunk in iter(lambda: source_file.read(_CHUNK_SIZE), b""):
                            output.write(chunk)
                            digest.update(chunk)
                    if digest.hexdigest() != entries[project_name]:
                        raise ValueError("La copia no supera la comprobación de integridad.")
                    json.loads(temporary.read_text(encoding="utf-8"))
                    os.replace(temporary, target)
                    temporary = None
                finally:
                    if temporary is not None:
                        temporary.unlink(missing_ok=True)
            else:
                with tempfile.TemporaryDirectory(
                    dir=parent, prefix=f".{target.name}.restore_"
                ) as temporary_directory:
                    temporary_root = Path(temporary_directory)
                    for relative, member in target_names.items():
                        destination = temporary_root.joinpath(*PurePosixPath(relative).parts)
                        destination.parent.mkdir(parents=True, exist_ok=True)
                        digest = hashlib.sha256()
                        with archive.open(member) as source_file, destination.open("wb") as output:
                            for chunk in iter(lambda: source_file.read(_CHUNK_SIZE), b""):
                                output.write(chunk)
                                digest.update(chunk)
                        if digest.hexdigest() != entries[relative]:
                            raise ValueError("La copia no supera la comprobación de integridad.")
                    manifest = json.loads(
                        (temporary_root / "proyecto.json").read_text(encoding="utf-8")
                    )
                    if not isinstance(manifest, dict):
                        raise ValueError("El manifiesto de la copia no es válido.")
                    temporary_root.replace(target)
            return target
    except (BadZipFile, zlib.error) as exc:
        raise ValueError("El archivo seleccionado no es una copia ZIP válida.") from exc
