"""Actualiza los informes vinculados y exporta el maestro con Writer aislado."""
from pathlib import Path
import subprocess
import sys
import time
import uuid

import uno

from _libreoffice_pending_check import property_value


def check_table_header_styles(document):
    """Comprueba la fuente editable real de los dos estilos de tabla en Writer."""
    styles = document.StyleFamilies.getByName("ParagraphStyles")
    for name in ("TableHeader", "TableHeaderRight"):
        assert styles.hasByName(name), name
        font = styles.getByName(name).CharFontName
        assert font == "Arial Narrow", (name, font)


def export_updated_master(master, reports):
    """Comprueba estilos individuales y exporta el maestro tras actualizar vínculos."""
    pipe = "budget_master_" + uuid.uuid4().hex
    process = subprocess.Popen([
        str(Path(sys.executable).with_name("soffice.com")),
        f"-env:UserInstallation={(master.parent / 'budget-master-profile').as_uri()}",
        "--headless", "--norestore", "--nodefault", "--nofirststartwizard",
        f"--accept=pipe,name={pipe};urp;StarOffice.ComponentContext",
    ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    desktop = document = None
    try:
        local = uno.getComponentContext()
        resolver = local.ServiceManager.createInstanceWithContext("com.sun.star.bridge.UnoUrlResolver", local)
        deadline = time.monotonic() + 60
        while True:
            try:
                context = resolver.resolve(f"uno:pipe,name={pipe};urp;StarOffice.ComponentContext")
                break
            except uno.getClass("com.sun.star.connection.NoConnectException"):
                if time.monotonic() >= deadline:
                    raise
                time.sleep(0.1)
        desktop = context.ServiceManager.createInstanceWithContext("com.sun.star.frame.Desktop", context)
        for report in reports:
            standalone = desktop.loadComponentFromURL(report.as_uri(), "_blank", 0, (
                property_value("Hidden", True), property_value("MacroExecutionMode", 0),
                property_value("UpdateDocMode", 0),
            ))
            try:
                check_table_header_styles(standalone)
            finally:
                standalone.close(True)
        document = desktop.loadComponentFromURL(master.as_uri(), "_blank", 0, (
            property_value("Hidden", True), property_value("MacroExecutionMode", 0),
            property_value("UpdateDocMode", 0),
        ))
        for phase in (1, 2):
            document.updateLinks()
            document.TextFields.refresh()
            document.refresh()
            check_table_header_styles(document)
            document.storeToURL((master.parent / f"budget-master-{phase}.pdf").as_uri(), (
                property_value("FilterName", "writer_globaldocument_pdf_Export"),
                property_value("Overwrite", True),
            ))
        document.store()
        document.close(True)
        document = desktop.loadComponentFromURL(master.as_uri(), "_blank", 0, (
            property_value("Hidden", True), property_value("MacroExecutionMode", 0),
            property_value("UpdateDocMode", 0),
        ))
        check_table_header_styles(document)
    finally:
        if document is not None:
            document.close(True)
        if desktop is not None:
            desktop.terminate()
        else:
            process.terminate()
        process.wait(timeout=10)


if __name__ == "__main__":
    export_updated_master(Path(sys.argv[1]).resolve(), [Path(arg).resolve() for arg in sys.argv[2:]])
