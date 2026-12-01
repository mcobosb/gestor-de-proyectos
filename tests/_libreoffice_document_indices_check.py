"""Comprueba los índices de planos y presupuesto en Writer."""
from pathlib import Path
import shutil
import subprocess
import sys
import time
import uuid

import uno

from _libreoffice_pending_check import property_value


def check_indices(document):
    """Comprueba posiciones y referencias de página de ambos índices."""
    cursor = document.CurrentController.ViewCursor

    def bookmark_page(name):
        """Obtiene la página actual de un marcador del maestro."""
        cursor.gotoRange(document.Bookmarks.getByName(name).Anchor, False)
        return cursor.Page

    for number, targets in (
        (2, ("ProjectPlanStart1", "ProjectPlanStart2")),
        (4, ("ProjectDocumentStart1", "ProjectDocumentStart2", "ProjectDocumentStart3")),
    ):
        cover = bookmark_page(f"ProjectMajorDocumentStart{number}")
        index_page = bookmark_page(f"ProjectDocumentIndexStart{number}")
        assert index_page == cover + 1, (number, cover, index_page)
        assert bookmark_page(targets[0]) > index_page, number
        references = [
            field for field in document.TextFields
            if field.supportsService("com.sun.star.text.TextField.GetReference")
            and field.SourceName in targets
        ]
        for target in targets:
            page = bookmark_page(target)
            matches = []
            for field in references:
                cursor.gotoRange(field.Anchor, False)
                if field.SourceName == target and cursor.Page == index_page:
                    matches.append(field)
            assert len(matches) == 1, (target, len(matches))
            assert int(matches[0].getPresentation(False)) == page, (target, page)
    return bookmark_page("ProjectDocumentStart2")


def check(master, replacement, first_budget):
    """Verifica el maestro antes y después de sustituir y actualizar un informe."""
    pipe = "document_indices_" + uuid.uuid4().hex
    process = subprocess.Popen([
        str(Path(sys.executable).with_name("soffice.com")),
        f"-env:UserInstallation={(master.parent / 'indices-profile').as_uri()}",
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
        document = desktop.loadComponentFromURL(master.as_uri(), "_blank", 0, (
            property_value("Hidden", True), property_value("MacroExecutionMode", 0),
            property_value("UpdateDocMode", 0),
        ))
        previous_page = None
        for phase in (1, 2):
            if phase == 2:
                shutil.copyfile(replacement, first_budget)
                document.updateLinks()
            document.TextFields.refresh()
            document.refresh()
            page = check_indices(document)
            if previous_page is not None:
                assert page > previous_page, (previous_page, page)
            previous_page = page
            document.storeToURL((master.parent / f"indices-check-{phase}.pdf").as_uri(), (
                property_value("FilterName", "writer_globaldocument_pdf_Export"),
                property_value("Overwrite", True),
            ))
    finally:
        if document is not None:
            document.close(True)
        if desktop is not None:
            desktop.terminate()
        else:
            process.terminate()
        process.wait(timeout=10)


if __name__ == "__main__":
    check(*(Path(arg).resolve() for arg in sys.argv[1:4]))
