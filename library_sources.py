"""Fuentes de bibliotecas y catálogos configuradas para esta instalación."""
from __future__ import annotations

from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZipFile, is_zipfile

from app_paths import application_directory


ROOT = application_directory(__file__) / "tools"
SOURCES = {
    "price_justification": ("Fichas de justificación de precios", "redaccion/price_justification/BIBLIOTECA.zip", ()),
    "rcd": ("Fichas de residuos de construcción y demolición", "redaccion/rcd/BIBLIOTECA.zip", ()),
    "safety_health": ("Fichas de seguridad y salud", "redaccion/safety_health/BIBLIOTECA.zip", ()),
    "pptp": ("Fichas del pliego de prescripciones técnicas", "redaccion/pptp/BIBLIOTECA.zip", ()),
    "quality_assurance": ("Fichas de aseguramiento de la calidad", "redaccion/quality_assurance/BIBLIOTECA.zip", ()),
    "safety_drawings": ("Planos de seguridad y salud", "redaccion/safety_health/PLANOS.zip", ()),
    "cpv": ("Vocabulario CPV", "cpv_2008_xls.zip", ("cpv_2008_ver_2013.xlsx",)),
    "pptp_docs": ("Documentación y normas del PPTP", "redaccion/pptp/docs", (
        "ntp_todas.csv", "unes.csv", "UNE_tematica_por_codigo_BCCA.csv",
    )),
    "quality_catalog": ("Controles y ensayos de calidad", "redaccion/quality_assurance", (
        "pac_matriz.csv", "ens_detalle.csv",
    )),
    "rcd_catalog": ("Códigos LER de residuos", "redaccion/rcd", ("Codigos_LER_BCCA2023.csv",)),
    "safety_catalog": ("Catálogos de seguridad y salud", "redaccion/safety_health/datos", (
        "catalogo_ss_vinculado_bcca2023.csv", "municipios_geonames.csv",
        "ntps.csv", "NTP_tematica_por_codigo_BCCA.csv", "riesgos_familia_bcca2023.csv",
        "seguridad_salud_relaciones_bcca2023.csv", "vinculos_familia_bcca2023.csv",
    )),
    "municipalities": ("Municipios y provincias", "", ("CMUN.csv", "CPRO.csv")),
    "sicess": ("Centros asistenciales SICESS", "redaccion/safety_health", ("centros_SICESS.sicess.sqlite3",)),
    "bim_rules": ("Equivalencias BIM a BCCA", "bim", ("bcca_2023_v02.json",)),
}
SOURCE_FILENAMES = {
    "price_justification": "Fichas Justificacion de precios.zip",
    "rcd": "Fichas Residuos.zip",
    "safety_health": "Fichas Seguridad y salud.zip",
    "pptp": "Fichas PPTP.zip",
    "quality_assurance": "Fichas Calidad.zip",
    "safety_drawings": "Planos Seguridad y salud.zip",
    "cpv": "Vocabulario CPV.zip",
    "pptp_docs": "Documentacion PPTP.zip",
    "quality_catalog": "Catalogo calidad.zip",
    "rcd_catalog": "Catalogo residuos.zip",
    "safety_catalog": "Catalogos seguridad y salud.zip",
    "municipalities": "Municipios y provincias.zip",
    "sicess": "Centros asistenciales SICESS.zip",
    "bim_rules": "Equivalencias BIM.zip",
    "sda": "Biblioteca SDA.zip",
}
_LIBRARY_MARKERS = {
    "price_justification": ("01_legislacion.md", "08_estructura_coste.md"),
    "rcd": ("01_memoria.md", "08_presupuesto.md"),
    "safety_health": ("01_objeto_y_alcance.md", "02_memoria_general.md"),
    "pptp": ("01_Introduccion.md", "09_Materiales_Ejecucion_Medicion_Abono.md"),
    "quality_assurance": ("01_objeto.md", "05_ensayos.md", "09_ensayos_clave.md"),
    "safety_drawings": ("A4/FSS_CIN_12_v01_20261124.svg",),
}

_sources: dict[str, str] = {}
_temporary: TemporaryDirectory | None = None


def configure_sources(sources: dict[str, str]) -> None:
    """Aplica las rutas globales sin alterar las preferencias guardadas."""
    global _sources
    _sources = dict(sources)


def _validate_archive(key: str, archive: ZipFile) -> None:
    """Comprueba el contenido antes de permitir su selección o extracción."""
    required = SOURCES[key][2] or _LIBRARY_MARKERS.get(key, ())
    names = archive.namelist()
    if len(names) != len(set(names)):
        raise ValueError("contiene nombres duplicados")
    missing = set(required) - set(names)
    if missing:
        raise ValueError("faltan archivos: " + ", ".join(sorted(missing)))
    if any(info.file_size > 100_000_000 for info in archive.infolist()):
        raise ValueError("contiene archivos demasiado grandes")
    if sum(info.file_size for info in archive.infolist()) > 500_000_000:
        raise ValueError("el contenido es demasiado grande")
    if not names or archive.testzip() is not None:
        raise ValueError("está vacío o contiene archivos dañados")


def validate_zip(key: str, path: Path) -> None:
    """Comprueba integridad, nombres duplicados y recursos obligatorios del ZIP."""
    try:
        with ZipFile(path) as archive:
            _validate_archive(key, archive)
    except (OSError, BadZipFile, RuntimeError, NotImplementedError, ValueError) as exc:
        raise ValueError(f"El ZIP de {SOURCES[key][0]} no es válido: {exc}") from exc


def find_sources(folder: Path, keys: set[str]) -> dict[str, Path]:
    """Localiza y valida los ZIP conocidos de una carpeta sin explorar subcarpetas."""
    expected = {SOURCE_FILENAMES[key].casefold(): key for key in keys}
    found: dict[str, Path] = {}
    try:
        for path in folder.iterdir():
            key = expected.get(path.name.casefold())
            if key is None or not path.is_file():
                continue
            if key in found:
                raise ValueError(f"Hay varios archivos llamados {SOURCE_FILENAMES[key]}.")
            if key == "sda":
                from tools.utilidades.sda.zip_library import validate_sda_zip
                validate_sda_zip(path)
            else:
                validate_zip(key, path)
            found[key] = path
    except OSError as exc:
        raise ValueError(f"No se pudo examinar la carpeta {folder}: {exc}") from exc
    return found


def configured_file(key: str, fallback: Path, sources: dict[str, str] | None = None) -> Path:
    """Resuelve un ZIP seleccionado o el archivo incluido, sin ocultar errores."""
    selected = (_sources if sources is None else sources).get(key, "")
    if not selected:
        return fallback
    path = Path(selected).expanduser()
    if not path.is_file() or not is_zipfile(path):
        raise ValueError(f"No se encuentra un ZIP válido de {SOURCES[key][0]}: {path}")
    return path


def source_directory(key: str, fallback: Path, sources: dict[str, str] | None = None) -> Path:
    """Materializa únicamente los archivos esperados de un ZIP de catálogos."""
    global _temporary
    selected = (_sources if sources is None else sources).get(key, "")
    if not selected:
        return fallback
    path = Path(selected).expanduser()
    if key == "pptp_docs" and path.is_dir():
        return path
    try:
        data = path.read_bytes()
        digest = sha256(data).hexdigest()
        if _temporary is None:
            _temporary = TemporaryDirectory(prefix="gestor-catalogos-")
        destination = Path(_temporary.name) / key / digest
        if not destination.is_dir():
            destination.parent.mkdir(parents=True, exist_ok=True)
            with TemporaryDirectory(dir=destination.parent) as staging:
                with ZipFile(BytesIO(data)) as archive:
                    _validate_archive(key, archive)
                    for name in SOURCES[key][2]:
                        (Path(staging) / name).write_bytes(archive.read(name))
                Path(staging).rename(destination)
        return destination
    except (OSError, BadZipFile, RuntimeError, NotImplementedError, ValueError) as exc:
        raise ValueError(f"No se pudo cargar el catálogo {SOURCES[key][0]}: {exc}") from exc


def source_file(key: str, fallback: Path) -> Path:
    """Obtiene un archivo de un catálogo o su versión incluida."""
    return source_directory(key, fallback.parent) / fallback.name
