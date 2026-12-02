"""Descubrimiento de herramientas Python y extensiones compiladas."""
from __future__ import annotations

from dataclasses import dataclass
import importlib
from importlib.machinery import ModuleSpec
from importlib.util import find_spec
from pathlib import Path
import pkgutil
import stat
import sys
from types import ModuleType
from typing import Any, Callable


@dataclass(frozen=True)
class Tool:
    """Contrato de una entrada del menu y sus integraciones opcionales."""

    name: str
    label: str
    order: int
    open: Callable[[Any], None]
    available: Callable[[Any], bool] | None = None
    restore: Callable[[dict], dict] | None = None
    before_save: Callable[[Any], None] | None = None
    open_qt: Callable | None = None
    before_save_qt: Callable | None = None
    install_toolbar_qt: Callable | None = None
    category: str = "redaccion"


def _optional_hook(module: ModuleType, name: str) -> Callable | None:
    """Valida un punto de integracion opcional sin ignorar valores incorrectos."""
    hook = getattr(module, name, None)
    if hook is not None and not callable(hook):
        raise ValueError(f"{name} debe ser una funcion.")
    return hook


def discover_tools(directory: Path) -> tuple[list[Tool], list[str]]:
    """Lee exclusivamente la carpeta indicada y comunica los modulos invalidos."""
    found: list[Tool] = []
    errors: list[str] = []
    try:
        mode = directory.stat().st_mode
    except FileNotFoundError:
        return found, errors
    except OSError as exc:
        return found, [f"{directory}: {exc}"]
    if not stat.S_ISDIR(mode):
        return found, [f"{directory}: no es una carpeta."]
    package = sys.modules.get("tools")
    if package is None:
        package = ModuleType("tools")
        package.__package__ = "tools"
        package.__spec__ = ModuleSpec("tools", loader=None, is_package=True)
        sys.modules["tools"] = package
    package.__path__ = [str(directory.resolve())]
    importlib.invalidate_caches()
    try:
        list(directory.iterdir())
        candidates = list(pkgutil.iter_modules([str(directory)]))
    except OSError as exc:
        return found, [f"{directory}: {exc}"]
    categories = ("redaccion", "seguimiento", "utilidades")
    entries = [
        (candidate, "tools", "redaccion")
        for candidate in candidates
        if not candidate.name.startswith("_") and candidate.name not in categories
    ]
    for category in categories:
        category_directory = directory / category
        try:
            try:
                mode = category_directory.stat().st_mode
            except FileNotFoundError:
                continue
            if not stat.S_ISDIR(mode):
                raise ValueError("No es una carpeta.")
            package_name = f"tools.{category}"
            previous = sys.modules.get(package_name)
            if previous is not None:
                paths = getattr(previous, "__path__", ())
                if not any(Path(path).resolve() == category_directory.resolve() for path in paths):
                    for cached_name in list(sys.modules):
                        if cached_name == package_name or cached_name.startswith(package_name + "."):
                            del sys.modules[cached_name]
            importlib.import_module(package_name)
            list(category_directory.iterdir())
            entries.extend(
                (candidate, package_name, category)
                for candidate in pkgutil.iter_modules([str(category_directory)])
                if not candidate.name.startswith("_")
            )
        except (ImportError, OSError, SyntaxError, ValueError, TypeError, AttributeError, RuntimeError, SystemExit) as exc:
            errors.append(f"{category}: {type(exc).__name__}: {exc}")
    names: set[str] = set()
    for candidate, package_name, category in entries:
        try:
            if candidate.name in names:
                raise ValueError("Nombre de herramienta duplicado.")
            module_name = f"{package_name}.{candidate.name}"
            previous = sys.modules.get(module_name)
            if previous is not None:
                origin = getattr(previous, "__file__", None)
                if origin is None or not Path(origin).resolve().is_relative_to(directory.resolve()):
                    for cached_name in list(sys.modules):
                        if cached_name == module_name or cached_name.startswith(module_name + "."):
                            del sys.modules[cached_name]
            spec = find_spec(module_name)
            if spec is None or spec.origin is None:
                raise ImportError(f"No se encuentra la entrada de {candidate.name}.")
            if not Path(spec.origin).resolve().is_relative_to(directory.resolve()):
                raise ImportError(f"La entrada de {candidate.name} no pertenece a tools.")
            module = importlib.import_module(module_name)
            label = getattr(module, "TOOL_LABEL", None)
            order = getattr(module, "TOOL_ORDER", 100)
            opener = getattr(module, "open_tool_qt", None) or getattr(
                module, "open_tool", None
            )
            if not isinstance(label, str) or not label.strip() or not callable(opener):
                raise ValueError(
                    "El modulo debe definir TOOL_LABEL y open_tool_qt(app)."
                )
            if not isinstance(order, int) or isinstance(order, bool):
                raise ValueError("TOOL_ORDER debe ser un entero.")
            found.append(Tool(
                candidate.name, label, order, opener,
                _optional_hook(module, "is_available"),
                _optional_hook(module, "restore_project_state"),
                _optional_hook(module, "before_project_save"),
                _optional_hook(module, "open_tool_qt"),
                _optional_hook(module, "before_project_save_qt"),
                _optional_hook(module, "install_toolbar_qt"),
                category,
            ))
            names.add(candidate.name)
        except (ImportError, OSError, SyntaxError, ValueError, TypeError, AttributeError, RuntimeError, SystemExit) as exc:
            errors.append(f"{candidate.name}: {type(exc).__name__}: {exc}")
    found.sort(key=lambda tool: (tool.order, tool.label.casefold(), tool.name))
    return found, errors
