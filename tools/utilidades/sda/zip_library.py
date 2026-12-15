"""Acceso editable y bloqueado a bibliotecas SDA almacenadas en ZIP."""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import tempfile
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile

from collaborative_storage import ProjectLockManager

from .generation import load_library


_REQUIRED = (
    "Datos/tarifa.csv", "Datos/categorias_sda.csv",
    "Datos/delegaciones.txt", "Plantilla/plantilla.odt",
)


def _digest(path: Path) -> str:
    """Calcula la huella del archivo sin cargarlo entero en memoria."""
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _extract(path: Path, destination: Path) -> str:
    """Valida las rutas y extrae exclusivamente la biblioteca SDA del ZIP."""
    try:
        with ZipFile(path) as archive:
            infos = archive.infolist()
            names: set[str] = set()
            for info in infos:
                name = info.filename.rstrip("/")
                parts = name.split("/")
                if (
                    not name or "\\" in name or name.startswith("/")
                    or any(not part or part in {".", ".."} or part.endswith((" ", "."))
                           or re.search(r'[<>:"|?*\x00-\x1f]', part)
                           or re.match(r"^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)", part, re.I)
                           for part in parts)
                    or stat.S_ISLNK(info.external_attr >> 16)
                    or name.casefold() in names
                ):
                    raise ValueError(f"Entrada ZIP no válida o duplicada: {info.filename}")
                names.add(name.casefold())
            if any(info.file_size > 100_000_000 for info in infos) or sum(
                info.file_size for info in infos
            ) > 1_000_000_000:
                raise ValueError("La biblioteca ZIP supera el tamaño admitido.")
            files = {info.filename for info in infos if not info.is_dir()}
            prefixes = {
                name[:-len(_REQUIRED[0])] for name in files
                if name.endswith(_REQUIRED[0])
                and (name == _REQUIRED[0] or name[:-len(_REQUIRED[0])].endswith("/"))
                and all(name[:-len(_REQUIRED[0])] + required in files for required in _REQUIRED)
            }
            if len(prefixes) != 1:
                raise ValueError("El ZIP debe contener una única biblioteca SDA completa.")
            prefix = prefixes.pop()
            for info in infos:
                if not info.filename.startswith(prefix):
                    continue
                relative = info.filename[len(prefix):].rstrip("/")
                if not relative:
                    continue
                target = destination.joinpath(*PurePosixPath(relative).parts)
                if info.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with archive.open(info) as source, target.open("xb") as output:
                        shutil.copyfileobj(source, output)
            (destination / "Historial").mkdir(exist_ok=True)
            load_library(destination)
            return prefix
    except (OSError, BadZipFile, RuntimeError, NotImplementedError, ValueError) as exc:
        raise ValueError(f"No se puede cargar la biblioteca SDA ZIP {path}: {exc}") from exc


def validate_sda_zip(path: Path) -> None:
    """Comprueba un ZIP SDA sin modificarlo ni reservarlo para edición."""
    with tempfile.TemporaryDirectory(prefix="sda-validar-") as directory:
        _extract(path, Path(directory))


class SdaZipLibrary:
    """Mantiene una copia de trabajo privada y confirma cambios en el ZIP bloqueado."""

    def __init__(self, path: Path) -> None:
        """Bloquea el archivo y prepara sus recursos sin modificarlo."""
        self.path = path.resolve()
        self.locks = ProjectLockManager()
        self.lock, message = self.locks.acquire(self.path, "sda")
        if self.lock is None:
            raise ValueError(f"No se puede editar la biblioteca SDA: {message}.")
        try:
            self.temporary = tempfile.TemporaryDirectory(prefix="sda-biblioteca-")
        except OSError:
            self.locks.release(self.lock)
            raise
        self.root = Path(self.temporary.name)
        try:
            self.digest = _digest(self.path)
            self.prefix = _extract(self.path, self.root)
            if _digest(self.path) != self.digest:
                raise ValueError("La biblioteca SDA ha cambiado durante su apertura.")
        except (OSError, ValueError):
            self.close()
            raise

    def renew(self) -> None:
        """Comprueba y renueva la propiedad del bloqueo."""
        if self.lock is None:
            raise ValueError("La biblioteca SDA ya no tiene bloqueo de edición.")
        ok, message = self.locks.renew(self.lock)
        if not ok:
            raise ValueError(f"No se puede editar la biblioteca SDA: {message}")

    def fingerprint(self, paths: tuple[str, ...]) -> dict[str, str]:
        """Identifica los archivos indicados para detectar cambios durante la escritura."""
        result = {}
        for item in paths:
            root = self.root / item
            children = (root,) if root.is_file() else root.rglob("*")
            for path in children:
                if path.is_symlink():
                    raise ValueError(f"No se admiten enlaces en la biblioteca SDA: {path}")
                if path.is_file():
                    result[path.relative_to(self.root).as_posix()] = _digest(path)
        return result

    def commit(self, paths: tuple[str, ...]) -> None:
        """Actualiza las rutas indicadas de forma atómica si el ZIP no ha cambiado."""
        self.renew()
        if _digest(self.path) != self.digest:
            raise ValueError("El ZIP SDA ha cambiado externamente; cierra y vuelve a abrir la biblioteca.")
        temporary = None
        try:
            local_before = self.fingerprint(paths)
            with tempfile.NamedTemporaryFile(
                dir=self.path.parent, prefix=".sda-", suffix=".zip", delete=False,
            ) as output:
                temporary = Path(output.name)
            with ZipFile(self.path) as original, ZipFile(temporary, "w", ZIP_DEFLATED) as updated:
                updated.comment = original.comment
                for info in original.infolist():
                    relative = info.filename[len(self.prefix):].rstrip("/") if info.filename.startswith(self.prefix) else ""
                    if relative and any(relative == item or relative.startswith(item + "/") for item in paths):
                        continue
                    if info.is_dir():
                        updated.writestr(info, b"")
                    else:
                        with original.open(info) as source, updated.open(info, "w") as target:
                            shutil.copyfileobj(source, target)
                for item in paths:
                    target = self.root.joinpath(*PurePosixPath(item).parts)
                    if target.is_file():
                        updated.write(target, self.prefix + item)
                    elif target.is_dir():
                        updated.writestr(self.prefix + item.rstrip("/") + "/", b"")
                        for child in sorted(target.rglob("*")):
                            if child.is_symlink():
                                raise ValueError(f"No se admiten enlaces en la biblioteca SDA: {child}")
                            name = self.prefix + child.relative_to(self.root).as_posix()
                            if child.is_dir():
                                updated.writestr(name + "/", b"")
                            elif child.is_file():
                                updated.write(child, name)
            self.renew()
            if _digest(self.path) != self.digest:
                raise ValueError("El ZIP SDA ha cambiado durante el guardado.")
            if self.fingerprint(paths) != local_before:
                raise ValueError("Los archivos de la biblioteca cambiaron durante el guardado.")
            digest = _digest(temporary)
            os.replace(temporary, self.path)
            temporary = None
            self.digest = digest
        except (BadZipFile, RuntimeError, NotImplementedError) as exc:
            raise ValueError(f"No se puede actualizar el ZIP SDA: {exc}") from exc
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    @contextmanager
    def transaction(self, paths: tuple[str, ...]):
        """Revierte los archivos locales si no se puede actualizar el ZIP."""
        originals = {}
        for item in paths:
            path = self.root.joinpath(*PurePosixPath(item).parts)
            originals[path] = path.read_bytes() if path.exists() else None
        committed = False
        try:
            yield
            self.commit(paths)
            committed = True
        finally:
            if not committed:
                for path, data in originals.items():
                    if data is None:
                        path.unlink(missing_ok=True)
                    else:
                        path.write_bytes(data)

    def close(self) -> None:
        """Libera el bloqueo y elimina la copia temporal privada."""
        if self.lock is not None:
            self.locks.release(self.lock)
            self.lock = None
        self.temporary.cleanup()
