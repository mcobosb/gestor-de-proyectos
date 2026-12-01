"""Comprueba los PDF de planos enlazados en un maestro Writer aislado."""
from pathlib import Path
import shutil
import subprocess
import sys
import time
import uuid

import uno

from _libreoffice_pending_check import property_value


def check(master, replacement, linked_pdf):
    """Actualiza el vínculo dos veces y guarda el resultado para examinarlo."""
    pipe = "plans_" + uuid.uuid4().hex
    process = subprocess.Popen([
        str(Path(sys.executable).with_name("soffice.com")),
        f"-env:UserInstallation={(master.parent / 'plans-profile').as_uri()}",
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
            property_value("UpdateDocMode", 3),
        ))
        for phase in (1, 2):
            if phase == 2:
                shutil.copyfile(replacement, linked_pdf)
            document.updateLinks()
            document.TextFields.refresh()
            document.refresh()
            names = [document.DrawPage.getByIndex(index).Name
                     for index in range(document.DrawPage.Count)]
            assert {"ProjectPlan1", "ProjectPlan2"} <= set(names), names
            cursor = document.CurrentController.ViewCursor
            cursor.gotoRange(document.Bookmarks.getByName("ProjectPlanStart1").Anchor, False)
            page = cursor.Page
            cursor.gotoRange(document.Bookmarks.getByName("ProjectPlanStart2").Anchor, False)
            assert cursor.Page == page + 1, (page, cursor.Page)
            refs = [
                field for field in document.TextFields
                if field.supportsService("com.sun.star.text.TextField.GetReference")
                and field.SourceName == "ProjectPlanStart1"
            ]
            assert len(refs) == 2 and all(
                int(field.getPresentation(False)) == page for field in refs
            ), page
            document.store()
            shutil.copyfile(master, master.parent / f"plans-check-{phase}.odm")
            document.storeToURL((master.parent / f"plans-check-{phase}.pdf").as_uri(), (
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
