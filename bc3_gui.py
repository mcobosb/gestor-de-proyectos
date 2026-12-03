"""Punto de entrada PySide6 y fachada compatible de los modelos presupuestarios."""
from __future__ import annotations


def main() -> int:
    """Inicia la aplicación PySide6 o el proceso auxiliar de geometría IFC."""
    import sys

    if len(sys.argv) > 1 and sys.argv[1] == "--ifc-geometry-worker":
        from tools.bim._geometry_worker import main as geometry_main

        return geometry_main(sys.argv[2:])
    from bc3_qt import main as qt_main

    return qt_main()


if __name__ == "__main__":
    raise SystemExit(main())
