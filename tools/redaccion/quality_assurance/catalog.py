"""Lectura del catálogo PAC y las fichas de ensayo de archivos CSV."""
from __future__ import annotations

import csv
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
import re
import unicodedata

from library_sources import source_directory

PAC_CSV_PATH = Path(__file__).with_name("pac_matriz.csv")
ENS_CSV_PATH = Path(__file__).with_name("ens_detalle.csv")
_LEGACY_SLIP_CRITERIA = (
    "• Clase 1 (Rd ≤ 15): zonas interiores secas.\n"
    "• Clase 2 (15 < Rd ≤ 35): interiores húmedos.\n"
    "• Clase 3 (Rd > 45): exteriores, aceras, piscinas y rampas ≥ 6%."
)
# DB-SUA 1, tabla 1.1: https://www.codigotecnico.org/pdf/Documentos/SUA/DBSUA.pdf
_SLIP_CRITERIA = (
    "CTE DB-SUA 1, cuando sea aplicable: clase 0, Rd ≤ 15; clase 1, 15 < Rd ≤ 35; "
    "clase 2, 35 < Rd ≤ 45; clase 3, Rd > 45. La clase exigible depende de la "
    "localización, pendiente y uso."
)


@dataclass(frozen=True)
class CatalogEntry:
    """Control o ensayo revisable con trazabilidad a la hoja de origen."""

    identifier: str
    label: str
    reference: str
    frequency: str
    criteria: str
    details: str


def _normalized(value: object) -> str:
    """Normaliza títulos de columna para tolerar diferencias de acentuación."""
    text = unicodedata.normalize("NFKD", str(value or "").casefold())
    return "".join(char for char in text if not unicodedata.combining(char))


def correct_legacy_slip_criteria(identifier: str, criteria: str) -> str:
    """Corrige la clasificación errónea original sin modificar criterios personalizados."""
    if identifier == "ENS-19" and criteria.strip() == _LEGACY_SLIP_CRITERIA:
        return _SLIP_CRITERIA
    return criteria


def load_catalog() -> tuple[CatalogEntry, ...]:
    """Carga los controles y ensayos de la fuente configurada."""
    directory = source_directory("quality_catalog", PAC_CSV_PATH.parent)
    return _load_catalog(directory / PAC_CSV_PATH.name, directory / ENS_CSV_PATH.name)


@lru_cache(maxsize=4)
def _load_catalog(pac_path: Path, ens_path: Path) -> tuple[CatalogEntry, ...]:
    """Indexa una versión concreta de los dos archivos del catálogo."""
    if not pac_path.is_file():
        raise FileNotFoundError(f"No se encuentra el catálogo de PACs: {pac_path}")
    if not ens_path.is_file():
        raise FileNotFoundError(f"No se encuentra el catálogo de ensayos: {ens_path}")
    
    entries = []
    
    # Cargar PACs desde CSV
    with open(pac_path, 'r', encoding='utf-8') as f:
        reader = csv.DictReader(f)
        if reader.fieldnames is None:
            raise ValueError("El CSV de PACs está vacío.")
        
        # Normalizar nombres de columnas para tolerancia de acentuación
        normalized_headers = {_normalized(h): h for h in reader.fieldnames}
        
        for row in reader:
            identifier = row.get(normalized_headers.get(_normalized("ID"), ""), "").strip()
            if not re.fullmatch(r"PAC-\d{2}", identifier):
                continue
            
            def get_value(header_key: str) -> str:
                """Obtiene el valor de una columna de PAC normalizada."""
                header = normalized_headers.get(_normalized(header_key), header_key)
                return str(row.get(header, "") or "").strip()
            
            details = "\n".join(
                f"- {label}: {value}"
                for label, value in (
                    ("Ámbito", get_value("Ámbito")),
                    ("Especialidad", get_value("Especialidad / Bloque")),
                    ("Tipo de control", get_value("Tipo de Control")),
                    ("Criticidad / PPI", get_value("Criticidad / PPI")),
                    ("Ensayos e inspecciones", get_value("Ensayos, Inspecciones y Parámetros Clave")),
                    ("Registros", get_value("Registro / Entregable Documental")),
                ) if value
            )
            
            entries.append(CatalogEntry(
                identifier=identifier,
                label=f"{identifier} — {get_value('Unidad de Obra / Hito de Control')}",
                reference=get_value("Referencia Normativa Exacta"),
                frequency=get_value("Frecuencia / Lote de Control"),
                criteria=get_value("Criterios de Aceptación / Tolerancias"),
                details=details,
            ))
    
    # Cargar Ensayos desde CSV
    with open(ens_path, 'r', encoding='utf-8') as f:
        reader = csv.DictReader(f)
        if reader.fieldnames is None:
            raise ValueError("El CSV de ensayos está vacío.")
        
        normalized_headers = {_normalized(h): h for h in reader.fieldnames}
        
        test_number = 0
        for row in reader:
            name = row.get(normalized_headers.get(_normalized("Nombre del Ensayo"), ""), "").strip()
            if not name:
                continue
            
            test_number += 1
            identifier = f"ENS-{test_number:02d}"
            
            def get_value(header_key: str) -> str:
                """Obtiene el valor de una columna de ensayo normalizada."""
                header = normalized_headers.get(_normalized(header_key), header_key)
                return str(row.get(header, "") or "").strip()
            
            details = "\n".join(
                f"- {label}: {value}"
                for label, value in (
                    ("Familia", get_value("Familia de Ensayo")),
                    ("Parámetro medido", get_value("Parámetro Medido")),
                    ("Momento y punto de toma", get_value("Momento y Punto de Toma")),
                    ("Motivo de rechazo", get_value("Motivo de Rechazo Inmediato")),
                    ("Protocolo y contraprueba", get_value("Protocolo de Actuación / Contraprueba")),
                ) if value
            )
            
            entries.append(CatalogEntry(
                identifier=identifier,
                label=f"{identifier} — {name}",
                reference=get_value("Norma UNE / EN / Pliego"),
                frequency="Según el lote del PAC aplicable y el pliego del proyecto.",
                criteria=correct_legacy_slip_criteria(
                    identifier, get_value("Valores Límite / Tolerancias Reglamentarias")
                ),
                details=details,
            ))
    
    # Validaciones
    identifiers = [entry.identifier for entry in entries]
    if len(identifiers) != len(set(identifiers)):
        raise ValueError("El catálogo de calidad contiene identificadores duplicados.")
    if not any(identifier.startswith("PAC-") for identifier in identifiers):
        raise ValueError("El CSV de PACs no contiene hitos PAC.")
    if not any(identifier.startswith("ENS-") for identifier in identifiers):
        raise ValueError("El CSV de ensayos no contiene fichas de ensayo.")
    return tuple(entries)


@lru_cache(maxsize=4)
def _catalog_index(entries: tuple[CatalogEntry, ...]) -> dict[str, CatalogEntry]:
    """Indexa una vez el catálogo por identificador estable."""
    return {entry.identifier: entry for entry in entries}


def get_catalog_entry(identifier: str) -> CatalogEntry:
    """Devuelve una ficha por ID o comunica que el identificador no existe."""
    try:
        return _catalog_index(load_catalog())[identifier]
    except KeyError as exc:
        raise ValueError(f"No existe la ficha de catálogo «{identifier}».") from exc
