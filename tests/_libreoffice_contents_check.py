"""Comprueba índices de anejos en una instancia aislada de Writer."""
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import uuid

import uno

from _libreoffice_pending_check import property_value


def check_catalog_indices(document, expected):
    """Compara cada índice de catálogo con sus títulos y sus páginas reales."""
    indices = list(document.DocumentIndexes)
    assert len(indices) == len(expected), len(indices)
    all_titles = {title for titles in expected for title in titles}
    for index, titles in zip(indices, expected):
        contents = index.Anchor.String
        cursor = document.CurrentController.ViewCursor
        cursor.gotoRange(index.Anchor.End, False)
        index_page = cursor.Page
        for other in all_titles.difference(titles):
            assert other not in contents, (other, contents)
        for title in titles:
            match = re.search(re.escape(title) + r"\s+(\d+)\b", contents)
            assert match, (title, contents)
            search = document.createSearchDescriptor()
            search.SearchString = title
            found = document.findAll(search)
            assert found.Count >= 2, (title, found.Count)
            cursor.gotoRange(found.getByIndex(found.Count - 1), False)
            assert int(match[1]) == cursor.Page, (title, match[1], cursor.Page)
            if title == titles[0]:
                assert cursor.Page > index_page, (title, index_page, cursor.Page)


def check_master_page_references(document, count):
    """Comprueba las referencias de página del índice general del maestro."""
    references = [
        field
        for field in document.TextFields
        if field.supportsService("com.sun.star.text.TextField.GetReference")
        and field.SourceName.startswith("ProjectDocumentStart")
    ]
    assert len({field.SourceName for field in references}) == count, len(references)
    for field in references:
        name = field.SourceName
        cursor = document.CurrentController.ViewCursor
        cursor.gotoRange(document.Bookmarks.getByName(name).Anchor, False)
        assert int(field.getPresentation(False)) == cursor.Page, (name, field.getPresentation(False), cursor.Page)


def check_document_cover_references(document):
    """Comprueba las páginas del índice general y su orden tras actualizar vínculos."""
    references = {
        field.SourceName: field for field in document.TextFields
        if field.supportsService("com.sun.star.text.TextField.GetReference")
        and field.SourceName.startswith("ProjectMajorDocumentStart")
    }
    assert len(references) == 4, references
    pages = []
    for number in range(1, 5):
        name = f"ProjectMajorDocumentStart{number}"
        cursor = document.CurrentController.ViewCursor
        cursor.gotoRange(document.Bookmarks.getByName(name).Anchor, False)
        assert int(references[name].getPresentation(False)) == cursor.Page, name
        pages.append(cursor.Page)
    assert pages == sorted(set(pages)), pages


def heading_format(document, title):
    """Obtiene el formato visible del encabezado, no de su entrada en el índice."""
    search = document.createSearchDescriptor()
    search.SearchString = title
    found = document.findAll(search)
    assert found.Count >= 1, (title, found.Count)
    cursor = document.Text.createTextCursorByRange(found.getByIndex(found.Count - 1))
    return (cursor.CharFontName, cursor.CharHeight, cursor.CharWeight, cursor.ParaAdjust)


def check(target, expected):
    """Actualiza vínculos e índices y contrasta sus páginas con los títulos."""
    pipe = "contents_" + uuid.uuid4().hex
    process = subprocess.Popen([
        str(Path(sys.executable).with_name("soffice.com")),
        f"-env:UserInstallation={(target.parent / 'contents-profile').as_uri()}",
        "--headless", "--norestore", "--nodefault", "--nofirststartwizard",
        f"--pidfile={target.parent / 'soffice.pid'}",
        f"--accept=pipe,name={pipe};urp;StarOffice.ComponentContext",
    ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    desktop = document = None
    try:
        local = uno.getComponentContext()
        resolver = local.ServiceManager.createInstanceWithContext(
            "com.sun.star.bridge.UnoUrlResolver", local,
        )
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
        document = desktop.loadComponentFromURL(target.as_uri(), "_blank", 0, (
            property_value("Hidden", True), property_value("MacroExecutionMode", 0),
            property_value("UpdateDocMode", 0),
        ))
        memory_format = None
        standalone_indices = (
            [("memoria.odt", expected[:1]), ("aneje1.odt", expected[1:2]),
             ("aneje2.odt", expected[2:3])]
            if isinstance(expected, list) else
            [(filename, [expected[name]]) for filename, name in (
                ("rcd.odt", "RcdContents"), ("precios.odt", "PricesContents"),
                ("calidad.odt", "QualityContents"), ("pptp.odt", "PPTPContents"),
                ("seguridad.odt", "ESSContents"),
            )]
        )
        for filename, local_expected in standalone_indices:
            standalone = desktop.loadComponentFromURL(
                (target.parent / filename).as_uri(), "_blank", 0, (
                    property_value("Hidden", True), property_value("MacroExecutionMode", 0),
                    property_value("UpdateDocMode", 0),
                ),
            )
            try:
                for index in standalone.DocumentIndexes:
                    index.update()
                standalone.TextFields.refresh()
                standalone.refresh()
                check_catalog_indices(standalone, local_expected)
                if filename == "memoria.odt":
                    memory_format = heading_format(standalone, expected[0][0])
            finally:
                standalone.close(True)
        if not isinstance(expected, list):
            standalone = desktop.loadComponentFromURL(
                (target.parent / "varios.odt").as_uri(), "_blank", 0, (
                    property_value("Hidden", True), property_value("MacroExecutionMode", 0),
                    property_value("UpdateDocMode", 0),
                ),
            )
            try:
                assert standalone.DocumentIndexes.Count == 2
                standalone.storeToURL((target.parent / "varios.pdf").as_uri(), (
                    property_value("FilterName", "writer_pdf_Export"),
                    property_value("Overwrite", True),
                ))
            finally:
                standalone.close(True)
        if isinstance(expected, list):
            assert heading_format(document, expected[0][0]) == memory_format
            check_master_page_references(document, len(expected))
            check_document_cover_references(document)
        for refreshed in (False, True):
            if refreshed:
                if isinstance(expected, list):
                    shutil.copyfile(target.parent / "memoria-reemplazo.odt", target.parent / "memoria.odt")
                document.updateLinks()
            for _ in range(2):
                document.TextFields.refresh()
                for index in document.DocumentIndexes:
                    index.update()
                document.refresh()
            pdf = target.with_name(f"{target.stem}-{'updated' if refreshed else 'initial'}.pdf")
            document.storeToURL(pdf.as_uri(), (
                property_value("FilterName", "writer_globaldocument_pdf_Export"),
                property_value("Overwrite", True),
            ))
            for titles in (expected if isinstance(expected, list) else expected.values()):
                for title in titles:
                    search = document.createSearchDescriptor()
                    search.SearchString = title
                    found = document.findAll(search)
                    assert found.Count == 1, (title, found.Count)
            if isinstance(expected, list) and refreshed:
                search = document.createSearchDescriptor()
                search.SearchString = "MEMORY_NEW"
                assert document.findAll(search).Count == 1
            if isinstance(expected, list):
                assert heading_format(document, expected[0][0]) == memory_format
                check_master_page_references(document, len(expected))
                check_document_cover_references(document)
                continue
            header_count = 0
            for table in document.TextTables:
                if table.getCellByName("A1").String != "HEADER_PLAIN":
                    continue
                for name in ("A1", "B1", "C1"):
                    cell = table.getCellByName(name)
                    cursor = cell.createTextCursor()
                    cursor.goRight(1, True)
                    actual = (cursor.CharFontName, cursor.CharHeight, cursor.CharWeight)
                    assert actual == ("Arial Narrow", 8.0, 150.0), actual
                    assert cell.BackColor == 0x4472C4, cell.BackColor
                    header_count += 1
            assert header_count == 3, header_count
            print(f"OK: índices locales ocultos; vínculos actualizados={refreshed}.",
                  flush=True)
    finally:
        if document is not None:
            document.close(True)
        if desktop is not None:
            desktop.terminate()
        else:
            process.terminate()
        process.wait(timeout=10)


if __name__ == "__main__":
    check(Path(sys.argv[1]).resolve(), json.loads(Path(sys.argv[2]).read_text(encoding="utf-8")))
