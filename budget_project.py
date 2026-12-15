"""Casos de uso y persistencia de proyectos sin dependencia de framework GUI."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
import json
import math
import os
from pathlib import Path
import re
import tempfile
from typing import Any
from uuid import uuid4

from budget_core import (
    Bc3Dataset,
    Bc3Certification,
    Concept,
    MeasurementLine,
    ProjectItem,
    format_chapter_code,
    format_measurement_lines,
    is_chapter_code,
    norm_code,
)
from budget_reports import ReportSettings


@dataclass(frozen=True)
class ProjectDocument:
    """Estado validado leído de un archivo JSON."""

    items: list[ProjectItem]
    chapter_order: list[str]
    chapter_titles: dict[str, str]
    settings: ReportSettings
    title: str | None
    source_budget_path: Path | None
    budget_dataset: Bc3Dataset | None
    planning: dict
    invoicing: dict
    rcds: dict
    safety_health: dict
    pptp: dict
    price_justification: dict
    quality_assurance: dict
    missing_source: Path | None = None
    chapter_ids: dict[str, str] | None = None
    subchapters: dict[str, list[str]] | None = None


def item_from_data(data: dict) -> ProjectItem:
    """Reconstruye una partida desde su representación JSON."""
    chapter = str(data["chapter"])
    subchapter = str(data.get("subchapter", ""))
    if not chapter and subchapter:
        raise ValueError("Una partida sin capítulo no puede tener subcapítulo.")
    round_import_total = data.get("round_import_total", False)
    if not isinstance(round_import_total, bool):
        raise ValueError("El redondeo del importe de la partida debe ser booleano.")
    measurement_lines = [
        MeasurementLine(
            comment=str(line.get("comment", "")),
            units=line.get("units"),
            length=line.get("length"),
            width=line.get("width"),
            height=line.get("height"),
            ltype=str(line.get("ltype", "")),
            k=float(line.get("k", 1.0)),
            ifc_global_id=str(line.get("ifc_global_id") or ""),
        )
        for line in data.get("measurement_lines", [])
    ]
    storage_id = str(data.get("storage_id") or data.get("id") or uuid4().hex)
    if not re.fullmatch(r"[0-9a-f]{32}", storage_id):
        raise ValueError("El UUID de la partida no es válido.")
    raw_bc3 = data.get("certification_bc3", {})
    if not isinstance(raw_bc3, dict):
        raise ValueError("Las certificaciones BC3 guardadas no son válidas.")
    certification_bc3: dict[str, Bc3Certification] = {}
    for key, entry in raw_bc3.items():
        try:
            month = date.fromisoformat(key)
            valid = (
                month.day == 1 and month.isoformat() == key and isinstance(entry, dict)
                and type(entry.get("number")) is int and entry["number"] > 0
                and all(math.isfinite(float(entry[name])) and float(entry[name]) >= 0
                        for name in ("quantity", "amount", "price"))
            )
        except (TypeError, ValueError, KeyError) as exc:
            raise ValueError("Las certificaciones BC3 guardadas no son válidas.") from exc
        if not valid:
            raise ValueError("Las certificaciones BC3 guardadas no son válidas.")
        certification_bc3[key] = {
            "number": entry["number"],
            "quantity": float(entry["quantity"]),
            "amount": float(entry["amount"]),
            "price": float(entry["price"]),
        }
    return ProjectItem(
        storage_id=storage_id,
        code=str(data["code"]),
        chapter=chapter,
        unit=str(data.get("unit", "")),
        summary=str(data.get("summary", "")),
        subchapter=subchapter,
        measurement=float(data.get("measurement", 0.0)),
        unit_price=float(data.get("unit_price", 0.0)),
        round_import_total=round_import_total,
        direct_unit_price=(
            float(data["direct_unit_price"])
            if data.get("direct_unit_price") is not None
            else None
        ),
        rendimiento=float(data.get("rendimiento", 0.0)),
        source=str(data.get("source", "manual")),
        reference_base=str(data.get("reference_base", "")),
        text=str(data.get("text", "")),
        measurement_detail=str(data.get("measurement_detail", "")),
        decomposition=[
            (str(code), float(quantity))
            for code, quantity in data.get("decomposition", [])
        ],
        component_prices={
            str(code): float(price)
            for code, price in data.get("component_prices", {}).items()
        },
        concept_type=str(data.get("concept_type", "")),
        component_types={
            str(code): str(kind)
            for code, kind in data.get("component_types", {}).items()
        },
        component_concepts={
            str(code): Concept(
                code=str(code),
                unit=str(concept.get("unit", "")),
                summary=str(concept.get("summary", "")),
                price=float(concept.get("price", 0.0)),
                ctype=str(concept.get("ctype", "0")),
                text=str(concept.get("text", "")),
                children=[
                    (str(child), float(quantity))
                    for child, quantity in concept.get("children", [])
                ],
            )
            for code, concept in data.get("component_concepts", {}).items()
        },
        measurement_lines=measurement_lines,
        planned_amounts={
            str(month): float(amount)
            for month, amount in data.get("planned_amounts", {}).items()
        },
        certifications={
            str(month): float(amount)
            for month, amount in data.get("certifications", {}).items()
        },
        certification_plans={
            str(month): float(amount)
            for month, amount in data.get("certification_plans", {}).items()
        },
        certification_justifications={
            str(month): str(text)
            for month, text in data.get("certification_justifications", {}).items()
        },
        certification_bc3=certification_bc3,
    )


def build_project_payload(state: Any) -> dict:
    """Serializa el estado editable de una fachada de proyecto."""
    source = (
        str(state.source_budget_path.resolve())
        if state.source_budget_path
        else None
    )
    return {
        "format_version": 2,
        "embedded_budget": getattr(getattr(state, "budget_dataset", None), "information_type", "") != "3",
        "title": state._project_title(),
        "source_budget_bc3": source,
        "chapters": {
            "order": state.chapter_order,
            "titles": state.chapter_titles,
            "ids": getattr(state, "chapter_ids", {}),
            "subchapters": getattr(state, "subchapters", {}),
        },
        "planning": state.planning_state,
        "invoicing": state.invoicing_state,
        "rcds": state.rcd_state,
        "safety_health": state.safety_health_state,
        "pptp": state.pptp_state,
        "price_justification": state.price_justification_state,
        "quality_assurance": getattr(state, "quality_assurance_state", {}),
        "report_settings": state.report_settings.to_dict(),
        "items": [
            _item_payload(
                item, require_complete=True,
                dataset=getattr(state, "budget_dataset", None),
            )
            for item in state.budget_items
        ],
    }


def _item_payload(
    item: ProjectItem, *, require_complete: bool = False, dataset: Bc3Dataset | None = None,
) -> dict:
    """Convierte una partida en su representación persistente."""
    return {
        "storage_id": item.storage_id,
        "code": item.code,
        "chapter": item.chapter,
        "subchapter": item.subchapter,
        "unit": item.unit,
        "summary": item.summary,
        "measurement": item.measurement,
        "unit_price": item.unit_price,
        "round_import_total": item.round_import_total,
        "direct_unit_price": item.direct_unit_price,
        "rendimiento": item.rendimiento,
        "source": item.source,
        "reference_base": item.reference_base,
        "text": item.text,
        "measurement_detail": item.measurement_detail,
        "component_prices": item.component_prices,
        "concept_type": item.concept_type,
        "component_types": item.component_types,
        "component_concepts": {
            code: {
                "unit": concept.unit,
                "summary": concept.summary,
                "price": concept.price,
                "ctype": concept.ctype,
                "text": concept.text,
                "children": concept.children,
            }
            for code, concept in item.snapshot_component_concepts(dataset, require_complete=require_complete).items()
        },
        "planned_amounts": item.planned_amounts,
        "certifications": item.certifications,
        "certification_plans": item.certification_plans,
        "certification_justifications": item.certification_justifications,
        "certification_bc3": item.certification_bc3,
        "measurement_lines": [
            {
                "comment": line.comment,
                "units": line.units,
                "length": line.length,
                "width": line.width,
                "height": line.height,
                "ltype": line.ltype,
                "k": line.k,
                **({"ifc_global_id": line.ifc_global_id} if line.ifc_global_id else {}),
            }
            for line in item.measurement_lines
        ],
        "decomposition": item.decomposition,
    }


def read_project(
    project_path: Path,
    default_settings: ReportSettings,
    *,
    budget_dataset: Bc3Dataset | None = None,
    source_budget_path: Path | None = None,
) -> ProjectDocument:
    """Valida un proyecto JSON y carga su BC3 de origen cuando está disponible."""
    raw = json.loads(project_path.read_text(encoding="utf-8"))
    payload = {"items": raw} if isinstance(raw, list) else raw
    return decode_project_payload(
        payload,
        project_path,
        default_settings,
        budget_dataset=budget_dataset,
        source_budget_path=source_budget_path,
    )


def decode_project_payload(
    payload: object,
    project_path: Path,
    default_settings: ReportSettings,
    *,
    budget_dataset: Bc3Dataset | None = None,
    source_budget_path: Path | None = None,
) -> ProjectDocument:
    """Valida un payload ya ensamblado desde archivos divididos o JSON legado."""
    if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
        raise ValueError("El archivo no contiene una lista de partidas válida.")
    settings = ReportSettings.from_dict(
        payload.get("report_settings", default_settings.to_dict())
    )
    missing_source: Path | None = None
    if source_budget_path is not None:
        declared_source = payload.get("source_budget_bc3")
        if declared_source is not None and Path(str(declared_source)).name != source_budget_path.name:
            raise ValueError(
                f"El proyecto está asociado a '{declared_source}', "
                f"no a '{source_budget_path.name}'."
            )
    embedded_budget = payload.get("embedded_budget") is True
    if embedded_budget:
        budget_dataset = None
    if source_budget_path is None and payload.get("source_budget_bc3"):
        source_budget_path = Path(str(payload["source_budget_bc3"]))
        if not source_budget_path.is_absolute():
            source_budget_path = project_path.parent / source_budget_path
        if not embedded_budget:
            if source_budget_path.is_file():
                budget_dataset = Bc3Dataset(source_budget_path)
            else:
                local_source = project_path.parent / source_budget_path.name
                if local_source.is_file():
                    source_budget_path = local_source
                    budget_dataset = Bc3Dataset(local_source)
                else:
                    missing_source = source_budget_path
    items: list[ProjectItem] = []
    for entry in payload["items"]:
        if not isinstance(entry, dict):
            raise ValueError("Hay una partida con datos no válidos.")
        item = item_from_data(entry)
        if embedded_budget:
            item.snapshot_component_concepts(None, require_complete=True)
        items.append(item)
    if budget_dataset is not None:
        hierarchy = {
            item.code: (item.chapter, item.subchapter)
            for item in budget_dataset.to_project_items()
        }
        for item, entry in zip(items, payload["items"]):
            if "subchapter" in entry or not item.chapter:
                continue
            origin = hierarchy.get(item.code)
            if origin is not None:
                item.chapter, item.subchapter = origin
    for item in items:
        item.set_indirect_costs(settings.indirect_costs)
    storage_ids = [item.storage_id for item in items]
    if len(storage_ids) != len(set(storage_ids)):
        raise ValueError("Hay partidas con UUID repetidos en el proyecto.")
    chapters = payload.get("chapters", {})
    order = chapters.get("order", []) if isinstance(chapters, dict) else []
    chapter_order = [str(code) for code in order if str(code)]
    for item in items:
        if item.chapter and item.chapter not in chapter_order:
            chapter_order.append(item.chapter)
    titles = chapters.get("titles", {}) if isinstance(chapters, dict) else {}
    chapter_titles = (
        {str(code): str(title) for code, title in titles.items()}
        if isinstance(titles, dict)
        else {}
    )
    if budget_dataset is not None:
        for code, concept in budget_dataset.concepts.items():
            if is_chapter_code(code) and not code.endswith("##"):
                chapter_titles.setdefault(code, concept.summary)
    title = payload.get("title")
    chapter_ids = chapters.get("ids", {}) if isinstance(chapters, dict) else {}
    subchapters = chapters.get("subchapters", {}) if isinstance(chapters, dict) else {}
    if not isinstance(subchapters, dict) or any(
        not isinstance(code, str) or not isinstance(entries, list)
        or any(not isinstance(entry, str) or not entry for entry in entries)
        or len(entries) != len(set(entries))
        for code, entries in subchapters.items()
    ):
        raise ValueError("La estructura de subcapítulos no es válida.")
    if any(code not in chapter_order for code in subchapters):
        raise ValueError("Hay subcapítulos asociados a un capítulo inexistente.")
    return ProjectDocument(
        items=items,
        chapter_order=chapter_order,
        chapter_titles=chapter_titles,
        settings=settings,
        title=str(title) if title else None,
        source_budget_path=source_budget_path,
        budget_dataset=budget_dataset,
        planning=dict(payload.get("planning", {})),
        invoicing=dict(payload.get("invoicing", {})),
        rcds=dict(payload.get("rcds", {})),
        safety_health=dict(payload.get("safety_health", {})),
        pptp=dict(payload.get("pptp", {})),
        price_justification=dict(payload.get("price_justification", {})),
        quality_assurance=dict(payload.get("quality_assurance", {})),
        missing_source=missing_source,
        chapter_ids=(
            {str(code): str(value) for code, value in chapter_ids.items()}
            if isinstance(chapter_ids, dict)
            else {}
        ),
        subchapters=subchapters,
    )


def write_project(path: Path, payload: dict) -> None:
    """Escribe un proyecto JSON mediante sustitución atómica."""
    atomic_json_write(path, payload)


def atomic_json_write(path: Path, payload: object) -> None:
    """Escribe JSON con un temporal único y reemplazo atómico en el mismo volumen."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as output:
            temporary = Path(output.name)
            json.dump(payload, output, ensure_ascii=False, indent=2)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
        temporary = None
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def project_title_for(state: Any) -> str:
    """Deduce el título del proyecto sin consultar controles visuales."""
    if state.project_title:
        return state.project_title
    if state.budget_dataset:
        for code, concept in state.budget_dataset.concepts.items():
            if code.endswith("##") and concept.summary:
                return concept.summary
    return "Presupuesto"


def chapter_title_for(state: Any, chapter: str) -> str:
    """Deduce el título de un capítulo desde proyecto o bases cargadas."""
    if not chapter:
        return "Sin capítulo"
    if chapter in state.chapter_titles:
        return state.chapter_titles[chapter]
    for dataset in (state.budget_dataset, *state.reference_bases):
        if dataset and chapter in dataset.concepts:
            summary = dataset.concepts[chapter].summary
            if summary:
                return summary
    return format_chapter_code(chapter)


def reference_base_for(state: Any, item: ProjectItem) -> Bc3Dataset | None:
    """Selecciona la base de referencia que corresponde a una partida."""
    reference_bases = getattr(state, "reference_bases", [])
    if item.reference_base:
        return next((base for base in reference_bases if base.path.stem == item.reference_base), None)
    matches = [base for base in reference_bases if item.code in base.concepts]
    return matches[0] if len(matches) == 1 else None


def component_dataset_for(state: Any, item: ProjectItem) -> Bc3Dataset | None:
    """Selecciona la fuente válida para resolver descomposiciones."""
    return (
        reference_base_for(state, item)
        if item.source == "BCCA"
        else getattr(state, "budget_dataset", None)
    )


def budget_concept_type(
    state: Any, item: ProjectItem, component_code: str | None = None
) -> str:
    """Calcula el tipo de una partida o componente respetando overrides."""
    from budget_config import CONCEPT_TYPES

    override = (
        item.concept_type
        if component_code is None
        else item.component_types.get(component_code, "")
    )
    if override in CONCEPT_TYPES and override != "chapter":
        return override
    code = item.code if component_code is None else component_code
    if code.startswith("%"):
        return "%"
    dataset = component_dataset_for(state, item)
    concept = item.component_concepts.get(code) if component_code is not None else None
    if concept is None:
        concept = dataset.concepts.get(code) if dataset else None
    if concept is None:
        return "0"
    if concept.ctype == "0" and component_code is not None and concept.children:
        return "aux"
    return concept.ctype if concept.ctype in {"0", "1", "2", "3"} else "0"


def report_components(
    state: Any, item: ProjectItem
) -> list[tuple[Concept, float, float]]:
    """Obtiene la descomposición efectiva utilizada por informes."""
    rows = item.cost_components(component_dataset_for(state, item))
    return rows + item.indirect_components()


def write_budget_bc3(target: Path, state: Any) -> None:
    """Escribe capítulos, partidas, mediciones y recursos efectivos en FIEBDC-3."""
    records = ["~V|Gestor de proyectos|FIEBDC-3/2020||ANSI|"]
    used: set[str] = set()

    def code_for(preferred: str, suffix: str = "") -> str:
        """Reserva un código único, manteniendo el original cuando es posible."""
        base = re.sub(r"[~|\\\r\n#]", "_", preferred.strip()) or "SIN_CODIGO"
        candidate = base + suffix
        index = 2
        while norm_code(candidate) in used:
            candidate = f"{base}_{index}{suffix}"
            index += 1
        used.add(norm_code(candidate))
        return candidate

    def text(value: str) -> str:
        """Valida que el texto no rompa los registros FIEBDC."""
        value = str(value)
        if "~" in value or "|" in value:
            raise ValueError("El texto contiene delimitadores BC3 no admitidos (~ o |).")
        return value

    def concept(code: str, unit: str, summary: str, price: float, kind: str, description: str = "") -> None:
        """Añade la definición y el texto opcional de un concepto."""
        records.append(f"~C|{code}|{text(unit)}|{text(summary)}|{price}||{kind}|")
        if description:
            records.append(f"~T|{code}|{text(description)}|")

    def decomposition(parent: str, children: list[tuple[str, float]]) -> None:
        """Escribe una relación ordenada de conceptos y rendimientos."""
        if children:
            detail = "".join(f"{child}\\1\\{quantity}\\" for child, quantity in children)
            records.append(f"~D|{parent}|{detail}|")

    root = code_for("PROYECTO", "##")
    concept(root, "", project_title_for(state), 0, "0")
    chapters = list(dict.fromkeys([
        *state.chapter_order, *(item.chapter for item in state.budget_items),
    ]))
    chapter_codes = {chapter: code_for(chapter.rstrip("#"), "#") for chapter in chapters}
    decomposition(root, [(chapter_codes[chapter], 1) for chapter in chapters])
    item_codes = [code_for(item.code) for item in state.budget_items]

    for chapter in chapters:
        chapter_code = chapter_codes[chapter]
        concept(chapter_code, "", chapter_title_for(state, chapter), 0, "0")
        items = [(index, item) for index, item in enumerate(state.budget_items)
                 if item.chapter == chapter]
        subchapters = list(dict.fromkeys([
            *getattr(state, "subchapters", {}).get(chapter, []),
            *(item.subchapter for _, item in items if item.subchapter),
        ]))
        sub_codes = {sub: code_for(sub.rstrip("#"), "#") for sub in subchapters}
        decomposition(chapter_code, [
            *((item_codes[index], item.measurement) for index, item in items if not item.subchapter),
            *((sub_codes[sub], 1) for sub in subchapters),
        ])
        for sub in subchapters:
            concept(sub_codes[sub], "", chapter_title_for(state, sub), 0, "0")
            decomposition(sub_codes[sub], [
                (item_codes[index], item.measurement)
                for index, item in items if item.subchapter == sub
            ])

        for index, item in items:
            item_code = item_codes[index]
            parent = sub_codes[item.subchapter] if item.subchapter else chapter_code
            concept(item_code, item.unit, item.summary, item.unit_price, "0", item.text)
            if any("\\" in line.comment or "\\" in line.ltype for line in item.measurement_lines):
                raise ValueError(f"La medición de {item.code} contiene el delimitador BC3 \\.")
            lines = [
                MeasurementLine(
                    comment=text(line.comment),
                    units=line.units, length=line.length, width=line.width,
                    height=line.height, ltype=line.ltype, k=line.k,
                )
                for line in item.measurement_lines
            ]
            records.append(
                f"~M|{parent}\\{item_code}|1\\|{item.measurement}|"
                f"{format_measurement_lines(lines)}|"
            )
            dataset = component_dataset_for(state, item)

            def resource(original: str, price: float | None, ancestors: set[str]) -> str:
                """Copia recursivamente un recurso con su precio efectivo."""
                if original in ancestors:
                    raise ValueError(f"Descomposición circular en el recurso {original}.")
                source = item.component_concepts.get(original)
                if source is None and dataset:
                    source = dataset.concepts.get(original)
                if source is None and price is None and original not in item.component_prices:
                    raise ValueError(f"No se dispone del recurso {original} de la partida {item.code}.")
                source = source or Concept(original, summary=original)
                effective_price = item.component_price(original, source.price) if price is None else price
                exported = code_for(original)
                kind = budget_concept_type(state, item, original)
                concept(exported, source.unit, source.summary, effective_price,
                        kind if kind in {"0", "1", "2", "3"} else "0", source.text)
                children = [
                    (resource(child, None, ancestors | {original}), quantity)
                    for child, quantity in source.children
                ]
                decomposition(exported, children)
                return exported

            children = []
            for child, quantity in item.decomposition:
                children.append((resource(child, None, set()), quantity))
            if item.indirect_costs and item.direct_unit_price is not None:
                if not children:
                    direct = code_for("DIRECTO")
                    concept(direct, item.unit, "Coste directo", item.direct_unit_price, "0")
                    children.append((direct, 1))
                indirect = code_for("%CI")
                concept(indirect, "%", "Costes indirectos", item.indirect_costs, "0")
                children.append((indirect, item.indirect_costs / 100))
            decomposition(item_code, children)

    target.write_bytes(("\r\n".join(records) + "\r\n").encode("cp1252"))
