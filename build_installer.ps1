$ErrorActionPreference = "Stop"

$repositoryRoot = $PSScriptRoot
Set-Location $repositoryRoot
$env:MPLBACKEND = "Agg"

$virtualEnvironmentPython = Join-Path $repositoryRoot ".venv\Scripts\python.exe"
if (Test-Path $virtualEnvironmentPython) {
    $python = $virtualEnvironmentPython
} else {
    $pythonCommand = Get-Command python -ErrorAction Stop
    $python = $pythonCommand.Source
}
& $python -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)"
if ($LASTEXITCODE -ne 0) {
    throw "Se requiere Python 3.11 o posterior. Crea el entorno con: py -3.11 -m venv .venv"
}
& $python -c "import sys; sys.exit(0 if sys.maxsize > 2**32 else 1)"
if ($LASTEXITCODE -ne 0) {
    throw "La compilación del instalador requiere Python de 64 bits."
}
$compilerOptions = @("--msvc=latest")
& $python -c "import sys; sys.exit(0 if sys.version_info < (3, 13) else 1)"
if ($LASTEXITCODE -eq 0) {
    $compilerOptions = @("--mingw64")
}

& $python -c "import nuitka"
if ($LASTEXITCODE -ne 0) {
    throw "Falta Nuitka. Instala las dependencias con: python -m pip install -r requirements.txt -r requirements-build.txt"
}
& $python -c "import cryptography, ifcopenshell.geom, numpy, pdfminer, pdfplumber, pypdfium2, PySide6; from vtkmodules.qt.QVTKRenderWindowInteractor import QVTKRenderWindowInteractor; import vtkmodules.vtkRenderingOpenGL2"
if ($LASTEXITCODE -ne 0) {
    throw "Faltan dependencias de ejecución. Instálalas con: python -m pip install -r requirements.txt"
}

$innoCompiler = Get-Command ISCC.exe -ErrorAction SilentlyContinue
if ($innoCompiler) {
    $innoCompilerPath = $innoCompiler.Source
} else {
    foreach ($innoVersion in 7, 6) {
        foreach ($programFilesDirectory in @(${env:ProgramFiles}, ${env:ProgramFiles(x86)})) {
            if (-not $programFilesDirectory) {
                continue
            }

            $defaultCompiler = Join-Path $programFilesDirectory "Inno Setup $innoVersion\ISCC.exe"
            if (Test-Path $defaultCompiler) {
                $innoCompilerPath = $defaultCompiler
                break
            }
        }

        if ($innoCompilerPath) {
            break
        }
    }
}
if (-not $innoCompilerPath) {
    throw "No se encuentra ISCC.exe. Instala Inno Setup 7 o 6, o añade ISCC.exe al PATH."
}

$nuitkaOutput = Join-Path $repositoryRoot "build\nuitka"
$distributionDirectory = Join-Path $nuitkaOutput "bc3_gui.dist"
$toolsOutput = Join-Path $nuitkaOutput "tools"
New-Item -ItemType Directory -Force -Path $toolsOutput | Out-Null
$compiledTools = @()
$toolsSource = Join-Path $repositoryRoot "tools"
foreach ($requiredResource in @(
    "iconos\logo.ico",
    "iconos\Arranque.jpg",
    "LICENSE",
    "docs\MANUAL_USUARIO.md"
)) {
    $resourcePath = Join-Path $repositoryRoot $requiredResource
    if (-not (Test-Path -LiteralPath $resourcePath -PathType Leaf)) {
        throw "Falta un recurso de distribución: $resourcePath"
    }
}
foreach ($requiredResource in @(
    "CMUN.csv",
    "CPRO.csv",
    "cpv_2008_xls.zip",
    "redaccion\safety_health\datos\ntps.csv",
    "redaccion\safety_health\datos\municipios_geonames.csv",
    "redaccion\safety_health\datos\NTP_tematica_por_codigo_BCCA.csv",
    "redaccion\pptp\docs\unes.csv",
    "redaccion\safety_health\datos\seguridad_salud_relaciones_bcca2023.csv",
    "redaccion\safety_health\datos\riesgos_familia_bcca2023.csv",
    "redaccion\safety_health\datos\vinculos_familia_bcca2023.csv",
    "redaccion\safety_health\datos\catalogo_ss_vinculado_bcca2023.csv",
    "redaccion\safety_health\BIBLIOTECA.zip",
    "redaccion\safety_health\centros_SICESS.sicess.sqlite3",
    "redaccion\safety_health\PLANOS.zip",
    "redaccion\pptp\BIBLIOTECA.zip",
    "redaccion\price_justification\BIBLIOTECA.zip",
    "redaccion\rcd\BIBLIOTECA.zip",
    "redaccion\quality_assurance\BIBLIOTECA.zip",
    "redaccion\quality_assurance\pac_matriz.csv",
    "redaccion\quality_assurance\ens_detalle.csv",
    "redaccion\rcd\Codigos_LER_BCCA2023.csv",
    "BCCA2023_V02.bc3"
)) {
    $resourcePath = Join-Path $toolsSource $requiredResource
    if (-not (Test-Path -LiteralPath $resourcePath -PathType Leaf)) {
        throw "Falta un recurso de las herramientas: $resourcePath"
    }
}
& $python -c "from pathlib import Path; import sys; from tools.redaccion.pptp.library import ZipLibrary; root = Path(sys.argv[1]) / 'redaccion' / 'pptp'; library = ZipLibrary(root / 'BIBLIOTECA.zip', root / 'docs'); print('Fichas PPTP:', len(library.entries))" $toolsSource
if ($LASTEXITCODE -ne 0) {
    throw "La biblioteca comprimida PPTP no es válida."
}
& $python -c "from pathlib import Path; import sys; from zipfile import ZipFile; path = Path(sys.argv[1]) / 'redaccion' / 'safety_health' / 'BIBLIOTECA.zip'; names = ZipFile(path).namelist(); required = {'01_objeto_y_alcance.md', '02_memoria_general.md'}; resources = {'RECURSOS/MATERIALES/', 'RECURSOS/MAQUINARIA/'}; sys.exit(1 if not required.issubset(names) or not all(any(name.startswith(prefix) for name in names) for prefix in resources) else 0)" $toolsSource
if ($LASTEXITCODE -ne 0) {
    throw "La biblioteca comprimida de Seguridad y Salud no contiene los documentos y recursos esperados."
}
foreach ($tool in Get-ChildItem $toolsSource -Filter "*.py" -Recurse -File) {
    $relativePath = $tool.FullName.Substring($toolsSource.Length + 1)
    $relativeDirectory = Split-Path $relativePath -Parent
    $isPackage = $tool.Name -eq "__init__.py"
    $parts = $relativePath -split '[\\/]'
    $packageRoot = $null
    if ($parts[0] -in @("redaccion", "seguimiento", "utilidades")) {
        if ($parts.Count -ge 3) {
            $packageRoot = Join-Path $parts[0] $parts[1]
        }
    } elseif ($parts.Count -ge 2 -and -not $parts[0].StartsWith("_")) {
        $packageRoot = $parts[0]
    }
    if ($packageRoot) {
        if (-not $isPackage -or $relativeDirectory -ne $packageRoot) {
            continue
        }
    } elseif ($isPackage) {
        continue
    }
    $moduleName = $tool.BaseName
    $compileTarget = $tool.FullName
    $packageOptions = @()
    if ($isPackage) {
        $moduleName = Split-Path $tool.DirectoryName -Leaf
        $compileTarget = $tool.DirectoryName
        $packageOptions = @("--include-package=$moduleName")
    }
    $moduleOutput = Join-Path $toolsOutput $relativePath.Replace(".py", "")
    if (Test-Path $moduleOutput) {
        Get-ChildItem -LiteralPath $moduleOutput -Filter "$moduleName*.pyd" -File |
            ForEach-Object { Remove-Item -LiteralPath $_.FullName -Force }
    }
    & $python -m nuitka `
        --module `
        --nofollow-imports `
        @packageOptions `
        @compilerOptions `
        --assume-yes-for-downloads `
        --output-dir=$moduleOutput `
        $compileTarget
    if ($LASTEXITCODE -ne 0) {
        throw "La compilación de la herramienta $($tool.Name) ha fallado."
    }
    $extension = @(Get-ChildItem $moduleOutput -Filter "$moduleName*.pyd")
    if ($extension.Count -ne 1) {
        throw "No se generó una única extensión compilada para $($tool.Name)."
    }
    $extensionName = $extension[0].Name
    if ($isPackage) {
        $relativeDirectory = Split-Path $relativeDirectory -Parent
    }
    $relativeDestination = $extensionName
    if ($relativeDirectory) {
        $relativeDestination = Join-Path $relativeDirectory $extensionName
    }
    $compiledTools += [pscustomobject]@{
        Source = $extension[0].FullName
        Destination = $relativeDestination
    }
}

& $python -m nuitka `
    --standalone `
    @compilerOptions `
    --assume-yes-for-downloads `
    --enable-plugin=pyside6 `
    --nofollow-import-to=tools `
    --nofollow-import-to="tools.*" `
    --windows-console-mode=disable `
    --windows-icon-from-ico=iconos\logo.ico `
    --company-name="Manuel Cobos Budia" `
    --product-name="Gestor de Proyectos" `
    --file-version=2.5.0 `
    --product-version=2.5.0 `
    --file-description="Gestión de presupuestos, planificación y certificaciones" `
    --output-dir=$nuitkaOutput `
    --output-filename=GestorDeProyectos.exe `
    --include-data-dir=iconos=iconos `
    --include-package-data=matplotlib `
    --include-package-data=pdfminer `
    --include-package-data=pypdfium2 `
    --include-package-data=pypdfium2_raw `
    --include-package=matplotlib `
    --include-package=openpyxl `
    --include-package=odf `
    --include-package=reportlab `
    --include-package=PIL `
    --include-package=PySide6 `
    --include-package=cryptography `
    --include-package=pdfplumber `
    --include-package=pdfminer `
    --include-package=pypdfium2 `
    --include-package=pypdfium2_raw `
    --include-module=ifcopenshell.geom.main `
    --include-module=ifcopenshell.util.shape `
    --include-module=ifcopenshell.util.element `
    --include-module=ifcopenshell.util.classification `
    --include-module=ifcopenshell.util.unit `
    --include-package-data=ifcopenshell `
    --include-module=vtkmodules.qt.QVTKRenderWindowInteractor `
    --include-module=vtkmodules.util.numpy_support `
    --include-module=vtkmodules.vtkCommonCore `
    --include-module=vtkmodules.vtkCommonDataModel `
    --include-module=vtkmodules.vtkCommonTransforms `
    --include-module=vtkmodules.vtkInteractionStyle `
    --include-module=vtkmodules.vtkRenderingCore `
    --include-module=vtkmodules.vtkRenderingOpenGL2 `
    --include-module=decimal `
    --include-module=calendar `
    --include-module=argparse `
    --include-module=contextlib `
    --include-module=html `
    --include-module=hashlib `
    --include-module=queue `
    --include-module=pickle `
    --include-module=sqlite3 `
    --include-module=threading `
    --include-module=traceback `
    --include-module=uuid `
    --include-module=subprocess `
    --include-module=textwrap `
    --include-module=urllib.parse `
    --include-module=shutil `
    --include-module=matplotlib.backends.backend_agg `
    --include-module=matplotlib.backends.backend_pdf `
    --noinclude-unittest-mode=nofollow `
    bc3_gui.py
if ($LASTEXITCODE -ne 0) {
    throw "La compilación Nuitka ha fallado."
}
if (-not (Test-Path (Join-Path $distributionDirectory "GestorDeProyectos.exe"))) {
    throw "Nuitka terminó sin generar el ejecutable esperado en $distributionDirectory."
}
if (Test-Path (Join-Path $distributionDirectory "bc3_gui.py")) {
    throw "La carpeta de distribución contiene código fuente sin compilar."
}
$qtPlugins = Join-Path $distributionDirectory "PySide6\qt-plugins"
if (-not (Test-Path -LiteralPath (Join-Path $qtPlugins "platforms\qwindows.dll") -PathType Leaf)) {
    throw "La distribución no contiene el complemento de plataforma Qt para Windows."
}
foreach ($pluginDirectory in Get-ChildItem -LiteralPath $qtPlugins -Directory) {
    Copy-Item -LiteralPath $pluginDirectory.FullName -Destination $distributionDirectory -Recurse -Force
}
$installedTools = Join-Path $distributionDirectory "tools"
New-Item -ItemType Directory -Force -Path $installedTools | Out-Null
$staleSdaResources = @("plantilla.odt", "tarifa.csv", "categorias_sda.csv", "delegaciones.txt")
foreach ($resourceName in $staleSdaResources) {
    $staleResource = Join-Path $installedTools "utilidades\sda\$resourceName"
    if (Test-Path -LiteralPath $staleResource -PathType Leaf) {
        Remove-Item -LiteralPath $staleResource -Force
    }
}
Get-ChildItem -LiteralPath $installedTools -Filter "*.pyd" -Recurse -File |
    ForEach-Object { Remove-Item -LiteralPath $_.FullName -Force }
foreach ($extension in $compiledTools) {
    $destination = Join-Path $installedTools $extension.Destination
    New-Item -ItemType Directory -Force -Path (Split-Path $destination -Parent) | Out-Null
    Copy-Item -LiteralPath $extension.Source -Destination $destination -Force
}
foreach ($resource in Get-ChildItem $toolsSource -Recurse -File) {
    if ($resource.Name -eq ".gitkeep" -or
        $resource.FullName -eq (Join-Path $toolsSource "bim\chesapeake_bay_bridge_tunnel_4x3.ifc") -or
        $resource.Extension -in @(".py", ".pyc", ".pyo", ".pyd") -or
        $resource.FullName -match '[\\/]__pycache__[\\/]') {
        continue
    }
    $relativePath = $resource.FullName.Substring($toolsSource.Length + 1)
    if ($relativePath -match '^utilidades[\\/]sda[\\/]') {
        continue
    }
    $destination = Join-Path $installedTools $relativePath
    New-Item -ItemType Directory -Force -Path (Split-Path $destination -Parent) | Out-Null
    Copy-Item -LiteralPath $resource.FullName -Destination $destination -Force
}
& $python -c "from pathlib import Path; import sys; from tool_loader import discover_tools; loaded, errors = discover_tools(Path(sys.argv[1])); root = Path(sys.argv[2]); expected = {p.name for base in (root, root / 'redaccion', root / 'seguimiento', root / 'utilidades') for p in base.iterdir() if p.is_dir() and not p.name.startswith('_') and p.name not in {'redaccion', 'seguimiento', 'utilidades'} and (p / '__init__.py').is_file()}; actual = {tool.name for tool in loaded}; print('\n'.join(errors)); print('Esperadas:', sorted(expected), 'Encontradas:', sorted(actual)); sys.exit(1 if errors or actual != expected else 0)" $installedTools $toolsSource
if ($LASTEXITCODE -ne 0) {
    throw "No se pueden cargar las herramientas compiladas de la distribución."
}

& $innoCompilerPath installer\GestorDeProyectos.iss
if ($LASTEXITCODE -ne 0) {
    throw "La creación del instalador con Inno Setup ha fallado."
}

Write-Host "Instalador creado en dist\GestorDeProyectos-Setup-2.5.0.exe"
