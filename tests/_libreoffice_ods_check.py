"""Comprueba el recálculo de una hoja económica en LibreOffice Calc."""
from pathlib import Path
import subprocess
import sys
import time
import uuid

import uno


def check(path):
    """Edita factores y precios, y comprueba los resultados en Calc."""
    pipe = "economic_ods_" + uuid.uuid4().hex
    process = subprocess.Popen([
        str(Path(sys.executable).with_name("soffice.com")),
        f"-env:UserInstallation={(path.parent / 'profile').as_uri()}",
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
        hidden = uno.createUnoStruct("com.sun.star.beans.PropertyValue")
        hidden.Name, hidden.Value = "Hidden", True
        document = desktop.loadComponentFromURL(path.as_uri(), "_blank", 0, (hidden,))
        sheet = document.Sheets.getByIndex(0)
        sheet.getCellRangeByName("F7").setValue(4)
        sheet.getCellRangeByName("M5").setValue(5)
        document.calculateAll()
        for address, expected in (("K8", 0), ("K9", 0), ("L4", 12), ("M4", 12),
                                  ("N4", 144), ("N3", 144)):
            cell = sheet.getCellRangeByName(address)
            assert cell.getValue() == expected, (address, cell.getValue(), cell.getFormula(), cell.getError())
    finally:
        if document is not None:
            document.close(True)
        if desktop is not None:
            desktop.terminate()
        else:
            process.terminate()
        process.wait(timeout=10)


if __name__ == "__main__":
    check(Path(sys.argv[1]).resolve())
