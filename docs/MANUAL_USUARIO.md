# Manual de usuario

## Gestor de Proyectos (v2.5.0)

Herramienta para preparar presupuestos, mediciones, planificación de obra y
certificaciones. Los ejemplos de rutas de este manual son ficticios.

## 1. Instalar y abrir

Instala Python 3.11 o posterior para Windows. Descarga el repositorio y
descomprímelo en una carpeta donde puedas escribir.

Abre PowerShell en esa carpeta y ejecuta:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe bc3_gui.py
```

En las siguientes ocasiones basta con ejecutar el último comando. Mantén juntos
los módulos principales y las carpetas `iconos` y `tools`.
La aplicación utiliza PySide6. En **Archivo → Configuración → Apariencia** puedes elegir el tema **Sistema**, **Claro** u **Oscuro**. Los tres usan acentos suaves: azul para el presupuesto y los botones principales, verde azulado para la base de referencia y la presencia de colaboradores, y ciruela para la pestaña activa.

En **Consultas → Instalaciones gestoras/productoras de residuos** se abre el
[buscador público SIRA de la Junta de Andalucía](https://www.juntadeandalucia.es/medioambiente/sira-buscador-publico/)
en el navegador.

En **Consultas → Bloques CAD** se abre [Bloques AutoCAD](https://www.bloquesautocad.com/)
en el navegador.

En **Archivo → Configuración → Estilos de documentos** puedes definir la
tipografía del proyecto: títulos, texto normal, listas, índice, tablas, cabecera,
pie y firma. Elige la fuente y el tamaño y usa **N**, **C** y **S** para
negrita, cursiva y subrayado. El punto junto a una letra indica que se conserva
el valor estándar. **Estándar** mantiene la tipografía predeterminada de cada función.
Los cambios se aplican al volver a generar los documentos; no modifican archivos
que ya se hayan exportado.
Los informes ODT de justificación de precios, PPTP, seguridad y salud, RCD y
calidad comparten la presentación del cuerpo, los títulos y las listas: heredan
los estilos de la plantilla cuando existen y aplican la tipografía configurada
para cada función. Las tablas y otros elementos propios de cada informe
conservan sus formatos específicos. El texto descriptivo de planificación usa
el mismo estilo de cuerpo, sin alterar el diagrama de Gantt.

Las tablas de datos usan **Arial Narrow** por defecto; los ajustes específicos
de tabla del proyecto prevalecen. Las cabeceras de mediciones con comentario,
unidades y dimensiones usan además **10 pt y negrita** por defecto. En PDF se
utiliza Helvetica si Arial Narrow no está instalada.

Los títulos de las tablas (captions) usan como base **Arial Narrow, 8 pt y
negrita**, tanto en PDF como en ODT. Los ajustes explícitos de **Títulos de
tabla** del proyecto tienen prioridad. En PDF se conserva la alternativa
Helvetica si Arial Narrow no está instalada.
El resumen de la actuación se justifica en el estudio RCD y en la tabla de
datos del proyecto de Seguridad y Salud. Sus viñetas mantienen la sangría
francesa y un solo tabulador tras el marcador, también al pegar texto con «•».
En RCD también se justifican los listados de **Prescripciones de almacenamiento,
manejo y gestión en obra** y **Normativa de referencia**, incluidas sus sublistas,
tanto en PDF como en ODT. Se conservan las sangrías, los tabuladores y los enlaces normativos.

Los índices de PDF, ODT y del maestro ODM comparten el título **ÍNDICE**,
sangrías por nivel, primer nivel en negrita, puntos guía y números de página
alineados a la derecha. Respetan la tipografía de **Índice** del proyecto.
Calidad, los documentos base de memoria y anejos y los informes detallados de
presupuesto y certificación también incluyen índice cuando tienen secciones
o capítulos. No se añade a resúmenes ni a documentos que solo contienen tablas.
PPTP conserva la profundidad elegida y Seguridad y Salud el índice de cada
documento. En ODT los índices son editables y se pueden actualizar en Writer.

Al arrancar, el programa examina `tools` junto a la aplicación y añade los módulos
disponibles a **Redacción**; **Certificaciones** y **Facturación** aparecen en
**Seguimiento**, y Motor BIM tiene su propio menú. **Utilidades** incluye
**Documentación SDA**.
En el instalador de Windows, la
**Instalación personalizada** permite marcar los módulos opcionales ofrecidos.
**Solo el programa base** incluye los catálogos de Consultas, Motor BIM y
Estructura documental. **Aseguramiento de la calidad** se incluye en la
instalación completa y puede seleccionarse en la personalizada.
La lista señala que **PPTP** y **Seguridad y Salud** usan códigos BCCA para las
correspondencias automáticas, y que en **RCDs** el cruce con BCCA2023 es opcional.
Al actualizar, desmarcar un módulo previamente instalado lo retira del menú sin
borrar sus bibliotecas editadas ni los datos del proyecto. Las bibliotecas ZIP
existentes se copian a las nuevas carpetas sin sobrescribir las que ya existan;
la copia anterior se conserva.

Para añadir o retirar una herramienta manualmente desde el código fuente,
coloca o mueve su carpeta completa y reinicia: `tools/redaccion/document_structure`,
`tools/redaccion/quality_assurance`, `tools/redaccion/price_justification`, `tools/redaccion/planning`,
`tools/redaccion/pptp`, `tools/redaccion/rcd`, `tools/redaccion/safety_health`, `tools/seguimiento/certifications`,
`tools/seguimiento/invoicing`, `tools/utilidades/sda` o `tools/bim`.
En código fuente cada carpeta contiene la entrada, los scripts y los recursos.
En la versión instalada la entrada y los scripts forman una extensión `.pyd`
en la carpeta superior, junto a la carpeta de recursos; para retirar una
herramienta instalada mueve ambos. Conserva `tools/_shared`, que contiene
cálculos y constantes comunes.
Si `tools` falta o está vacía, puedes seguir editando presupuestos. Los datos
guardados de las herramientas ausentes se conservan en el JSON sin recalcularse;
se muestra un aviso al abrir esos proyectos. Instala solo módulos de confianza.

### Documentación SDA

En **Utilidades → Documentación SDA** puedes preparar el documento técnico de
licitación de un contrato específico sin abrir un presupuesto. Completa los
datos del contrato, selecciona las cantidades de la tarifa y revisa el IVA,
las prórrogas, modificaciones y mejoras. Al abrir la utilidad por primera vez,
selecciona la biblioteca externa SDA. Contiene las carpetas **Datos**,
**Historial** y **Plantilla**. En **Datos** están `tarifa.csv`,
`categorias_sda.csv`, `delegaciones.txt` y `datos_facturacion.json`; en
**Plantilla**, `plantilla.odt`; y en **Historial**, una carpeta con los datos
completos de cada expediente. Si la biblioteca anterior tenía los recursos en su raíz, se
trasladan a estas carpetas sin sobrescribir archivos. La elección se recuerda.
Estos archivos no se incluyen en el instalador; conserva y proporciona
la biblioteca cuando instales la utilidad en otro equipo. La tarifa CSV usa
punto y coma, identificadores únicos en `id` y una columna cuyo nombre empiece
por `precio`; comprueba siempre su vigencia.
La carpeta **Datos** también contiene `datos_facturacion.json`, con la oficina
contable, el órgano gestor, la unidad tramitadora, el departamento no FACe y las
direcciones de facturación. Usa **Datos de facturación…** para crearlo o
editarlo; se vuelve a leer al generar cada expediente. Sin este archivo no se
puede generar el documento. Al cambiar de biblioteca se usan los datos de la
nueva carpeta. El departamento no FACe puede quedar vacío.
Si actualizas una instalación anterior, sus recursos SDA pueden permanecer en
la carpeta de instalación. Para retirarlos, copia primero cualquier cambio
que quieras conservar a la biblioteca externa y comprueba la copia; el
instalador no elimina automáticamente esos archivos antiguos.

En **Datos del contrato**, introduce el número y el texto de cada aplicación
presupuestaria y usa **Añadir** para incorporar más. El nombre del expediente
aparece bajo el título del documento. Los apartados de requisitos, ofertas,
características, mejoras, costes y otra documentación técnica son opcionales.
El encabezado de características comunes de los lotes se conserva cuando está
presente en la plantilla; si no se indican características, muestra «No procede».
Los campos de los apartados sin información también se rellenan con «No procede»
en el documento generado, sin modificar los datos guardados del expediente.
En los textos del formulario, `{{categoría-SDA}}` se sustituye por la categoría
seleccionada. Los valores insertados en el documento se convierten en texto
editable sin sombreado de campo; cambiar uno después no modifica las demás
apariciones. El importe base sin IVA se destaca en negrita.
Para la categoría de servicios de laboratorio se propone un texto editable de
entrega al técnico responsable; en las demás categorías se utiliza el lugar
indicado por el usuario.
La acreditación de la
competencia municipal se incluye en la tabla del documento: adapta su texto
general al expediente y comprueba la vigencia y aplicabilidad de sus referencias
jurídicas antes de utilizarlo. El texto introducido en el formulario sustituye
el de esa fila de la plantilla al generar.

Con **Editar plantilla** puedes abrir la plantilla de la biblioteca en el editor
ODT asociado. **Seleccionar plantilla** permite usar otra plantilla ODT de la
carpeta **Plantilla** de la biblioteca; la elección se recuerda. Al modificarla, conserva los campos
de usuario y la fila de aplicación presupuestaria para que la generación pueda
localizar los datos. Las plantillas anteriores con marcadores se adaptan al
generar sin modificarlas. La plantilla de la biblioteca incluye la fila de
acreditación y el pie con «Pág. X de Y». El documento técnico y el presupuesto
utilizan la tipografía configurada para los informes del proyecto; la cabecera y
el pie del documento técnico se conservan de la plantilla SDA. El texto normal y
las listas usan 10 pt por defecto, salvo que se configure otro tamaño.

En **Tarifa y presupuesto**, la tabla muestra el material, el ensayo, la empresa,
el año de tarifa, el precio y la unidad cuando están disponibles, además de la
cantidad y el importe. La búsqueda también consulta el resto de datos. La opción
**Solo ensayos con varias empresas** agrupa las líneas con igual material y nombre
de ensayo de distintas empresas; comprueba la metodología y la unidad antes de
comparar los precios, pues el nombre coincidente no garantiza su equivalencia.
En los campos de texto del contrato, comienza cada elemento en una línea nueva
con `- ` para generar una lista editable con viñetas en el documento SDA.
Cada línea conserva su propia cantidad y precio. Con **Carpeta de
biblioteca** se elige otra biblioteca externa completa; el indicador verde señala
que se han comprobado sus recursos obligatorios. **Editar biblioteca de ensayos**
permite modificar todos los campos de las líneas de la tarifa. Cada guardado
requiere autor y fecha y añade una entrada con su descripción al registro
`Datos/tarifa_historial.md`, visible en el editor. El registro conserva los
datos de las revisiones, no copias antiguas de la tarifa. Cambiar un identificador
puede impedir la recuperación de líneas de expedientes anteriores. Los textos
iniciales son básicos y reproducen las metodologías de la
fuente: revisa las descripciones y la vigencia de las normas antes de usarlas.

Elige la **Carpeta de salida (documentos y presupuestos)**, donde se guardarán
los archivos generados; se recuerda y puedes
cambiarla al generar. Al pulsar **Generar documento**, puedes revisar los
nombres propuestos y elegir la carpeta de los documentos. Por
defecto se proponen `GEX<año><número> - Documento tecnico licitacion SDA.odt`
y `GEX<año><número> - Presupuesto SDA.odt`. Los dos ODT se guardan directamente
en la carpeta elegida; `datos.json` queda en una subcarpeta de **Historial**
identificada por expediente, asunto y fecha de generación (`AAAA-MM-DD`).
Las carpetas anteriores conservan sus nombres.
El documento SDA muestra el total sin IVA en cifra y en letra, sin el desglose
del presupuesto. El presupuesto con IVA se mantiene en su apartado de la
plantilla; el presupuesto independiente recoge también el valor estimado.
El presupuesto incorpora el logotipo de la cabecera de la plantilla SDA
seleccionada y una línea horizontal.
Cada partida del presupuesto independiente presenta su
descripción, metodología, cantidad, precio e importe con el formato de los
informes económicos. Los registros de datos se versionan. Si un documento ya
existe, puedes confirmar su sobrescritura; los expedientes anteriores que
apunten al mismo archivo abrirán la nueva versión.

La pestaña **Historial** busca los expedientes de la biblioteca y abre los documentos desde
la ubicación guardada para cada expediente, aunque se cambie la carpeta de
documentos para generaciones posteriores. Si se mueve esa carpeta, habrá que
restablecerla para abrir sus documentos. Los expedientes de la carpeta de datos
anterior se copian al historial de la biblioteca sin borrar los originales ni
duplicar los documentos generados; sus enlaces siguen apuntando a la ubicación
original. Los expedientes que la biblioteca anterior guardaba en **Datos** se
trasladan a **Historial**. Si un índice antiguo no tiene su expediente, se
conserva y se advierte para poder recuperarlo. Un historial vacío es válido.
Al recuperar un expediente se utiliza la tarifa seleccionada y se advierte
si han cambiado sus líneas o precios. Los importes de cada línea se redondean
a céntimos antes de calcular el IVA; el valor estimado suma prórrogas,
modificaciones y mejoras a la base sin IVA.

El idioma se puede cambiar desde **Archivo → Configuración… → Idioma**.
Están disponibles español, inglés y francés. La preferencia se guarda en el
archivo global `preferencias.json`. Los botones de la aplicación y de los
diálogos se actualizan sin reiniciar. En Windows, al abrir, guardar o exportar
archivos y al seleccionar carpetas se utiliza el explorador nativo, con sus
accesos favoritos y carpetas vinculadas. Sus controles siguen el idioma de
Windows, que puede diferir del elegido para la aplicación.

La píldora **Referencias**, en la ventana principal y en las herramientas,
abre una nota breve y enlaces a las fuentes de consulta de esa ventana.
Las páginas se abren en el navegador solo al pulsar un enlace.

## 2. Crear o abrir un proyecto

En **Redacción → Estructura documental** puedes preparar la entrega del
proyecto. Guarda el proyecto, selecciona los apartados de memoria, anejos y
documentos que quieras incluir, y edita los nombres directamente en el árbol.
Los nombres se muestran en mayúsculas sin alterar el texto guardado ni el que editas.
El apartado **1.2. Anejos a la Memoria** agrupa los anejos en un desplegable;
el reportaje fotográfico y la ficha técnica aparecen primero. En **1.1. Memoria
Descriptiva y Justificativa** puedes marcar **Resumen del presupuesto**: se crea
un ODT base vacío en DOC04, enlazado desde el índice, que después se puede
sobrescribir desde la herramienta de Presupuesto.
En **DOCUMENTACIÓN COMPLEMENTARIA Y TRAMITACIÓN MUNICIPAL** puedes añadir un
anejo con una tabla rellenable que enumera los ficheros, autorizaciones,
tramitación ambiental, visado, replanteo y supervisión.
El **Reportaje fotográfico** se genera en blanco. La **Ficha técnica de la
obra** incluye una tabla editable: al generarla se completan los datos disponibles
del proyecto, el plazo y los presupuestos. El plazo
calculado de planificación tiene prioridad sobre el guardado en PPTP; fecha de
redacción, ámbito, características y motivación quedan vacíos para completarlos.
Los datos no se actualizan automáticamente en un ODT ya
generado: vuelve a generar la entrega para obtener los valores actuales. La
regeneración reemplaza los documentos generados, incluidas sus ediciones manuales.
Los demás ODT se crean como archivos base vacíos, con sus nombres, cabeceras, estructura
y estilos configurados para el proyecto, pero sin importar datos de las
herramientas. La memoria reúne sus secciones seleccionadas en un único documento;
cada anejo se genera por separado. Después, completa los campos necesarios desde
la herramienta correspondiente. Para cada plano se crea en **DOC02 - PLANOS** un
PDF llamado **PLANO NN - NOMBRE DEL PLANO.pdf**, enlazado desde el maestro. Si
asocias un PDF, se utiliza una copia de ese archivo; en otro caso se crea una
página de referencia con el nombre del plano. El archivo original asociado se
conserva también como adjunto en la carpeta común **PLANOS**. Las antiguas
plantillas ODT no se restauran.

El nombre inicial del maestro sigue el formato
**GEX<número de expediente>-ProyectoConstructivo.odm** y puedes cambiarlo
antes de generar. Al pulsar **Generar documentación**, elige la carpeta de
destino; se propone la última utilizada o, inicialmente, la carpeta del proyecto.
Dentro de ella, la aplicación crea **Documentos tecnicos**
con las carpetas **DOC01 - MEMORIA Y ANEJOS**, **DOC02 - PLANOS**,
**DOC03 - PLIEGO DE PRESCRIPCIONES TÉCNICAS PARTICULARES** y
**DOC04 - PRESUPUESTO**. Crea los archivos base seleccionados en ODT; también
crea la carpeta **PLANOS** para los archivos asociados y la carpeta **PRESUPUESTO**
para archivos adicionales. El maestro muestra la primera página de cada PDF
enlazado; al modificar el PDF de **DOC02 - PLANOS**, actualiza los vínculos en
LibreOffice para reflejar los cambios. Los informes ODT permanecen en **DOC04 - PRESUPUESTO**;
si los sustituyes por informes generados, actualiza también los vínculos del maestro.
El check de **DOCUMENTO N.º 3** crea el ODT base del pliego sin capítulos en el
árbol; la herramienta de PPTP puede completarlo y sobrescribirlo después. El
check de **DOCUMENTO N.º 4** marca todos sus informes, cuyos checks también
puedes activar individualmente. Cada informe seleccionado crea su ODT base vacío
(mediciones, cuadros de precios, descompuestos y presupuestos), que se puede
sobrescribir al generarlo desde la herramienta de Presupuesto.
El índice enlaza el PDF, mientras que los archivos originales asociados se
conservan como adjuntos. Los anejos se renombran y renumeran según la selección.
En el maestro, las portadas de planos y presupuesto van seguidas de sus índices:
recogen los elementos seleccionados y sus páginas dentro del ODM. Al actualizar
los vínculos, actualiza también los campos para reflejar los cambios de paginación.
Los archivos ajenos a la entrega no se sobrescriben.
La selección realizada y el nombre del maestro se guardan en el registro del
proyecto y se restauran al volver a abrir la estructura documental.

En **Configuración → Plantillas** puedes elegir una plantilla ODT y un logo JPEG.
Si no seleccionas una plantilla para el maestro, se genera sin carátula ni
cabecera; el índice, la trazabilidad y los vínculos se crean igualmente. En el
maestro, los pies de las páginas documentales identifican el documento, su
apartado y el número de página. Los dos cuadros de precios conservan la
cabecera del maestro y comparten el pie «DOCUMENTO Nº 4 - PRESUPUESTO -
CUADRO DE PRECIOS 1 Y 2 POR CAPÍTULOS», seguido del número de página.
Si eliges una plantilla, se conserva su carátula con los datos del proyecto,
presupuesto, plazo y fecha. El logo de la plantilla se conserva salvo que
selecciones otro. La plantilla elegida
debe aportar la carátula, sus marcadores, cabeceras, pies, estilos y formato.
Los documentos individuales utilizan la misma plantilla de cabecera para que
esta coincida con la del maestro.
No necesita contener una tabla de trazabilidad, filas de ejemplo ni un índice:
la aplicación sustituye su contenido anterior por la trazabilidad y el índice
generados con los documentos incluidos, en páginas propias que conservan el
diseño de la plantilla sin alterar la carátula. La hoja de
trazabilidad se presenta en A4 apaisado con Arial Narrow de 10 pt; los nombres
de documento aparecen en mayúsculas y enlazan con su archivo, excepto el maestro.
Tras la carátula se inserta una página completamente en blanco antes de la
trazabilidad.
Los anejos y planos incluyen su número y título completos en la tabla.
Los índices auxiliares de los documentos 1 y 4 no figuran en la trazabilidad.
Las columnas de fecha son más estrechas. Se evita un salto de página duplicado
antes de esta hoja.

El índice general enlaza **DOCUMENTO Nº 1** con el índice ODT de memoria y anejos
y **DOCUMENTO Nº 4** con el índice ODT del presupuesto. Ambos índices enlazan los
documentos generados de su apartado. El maestro también incluye la memoria, los
anejos, el pliego y los informes del presupuesto como subdocumentos. Cada plano
dispone de una página con su PDF vinculado; al sustituir el PDF, actualiza los
vínculos en LibreOffice. El maestro muestra únicamente el índice general: los
índices separados de los documentos 1, 2 y 4 y los índices locales de los ODT
generados por la aplicación no se muestran en él. Los índices añadidos manualmente
en Writer no se ocultan automáticamente. Las secciones y subsecciones de los ODT base se escriben
en mayúsculas y se numeran como **1.**, **1.1**, etc., reiniciando la numeración
en cada documento. Sus estilos conservan los de la plantilla y sus índices locales
permanecen disponibles y actualizables al abrir cada ODT por separado.
Cada documento con elementos seleccionados tiene una portada separadora en el
maestro.
Las rutas son relativas y se conserva la estructura de carpetas al mover la
entrega. Al abrir el maestro en LibreOffice,
acepta la actualización de enlaces o utiliza **Herramientas → Actualizar →
Vínculos** para incorporar los cambios de los subdocumentos.

En esa misma pestaña, **Carpeta de cajetines de planos (A4 / A3)** permite elegir
una carpeta mediante **Examinar…**. Se guarda con la configuración del proyecto
y puedes vaciarla para desvincularla. Dentro de esa carpeta, utiliza un SVG
para cada formato, con **A4** o **A3** en el nombre, por ejemplo `cajetin_A4.svg`
y `cajetin_A3.svg`. No se distinguen mayúsculas ni se buscan subcarpetas.
No se confunde A4 con A40. Si falta un formato, hay varios candidatos o un
nombre contiene A4 y A3, se avisa sin elegir otro tamaño ni un archivo arbitrario.
Las configuraciones antiguas que guardaban un archivo se resuelven desde su
carpeta, aplicando estas mismas reglas. No se modifican los SVG originales
ni los planos existentes al vincular la carpeta.
El botón **i**, junto al selector, explica cómo nombrar los campos de un **SVG**
y muestra el archivo y los campos reconocidos para A4 y A3, o el motivo por
el que no puede resolver cada formato. En Inkscape utiliza
**Propiedades del objeto → ID**, con un único objeto de texto editable por campo:
`titulo_proyecto`, `expediente`, `titulo_plano`, `numero_plano`, `escala`, `fecha`,
`autor` y `cargo`. Los IDs deben ser únicos, en minúsculas y sin llaves.
Si el cajetín tiene dos bloques de firma, utiliza además `autor_2` y `cargo_2`
para la segunda autoría y su titulación o cargo; ambos son opcionales.
La etiqueta visible del editor puede coincidir, pero el reconocimiento se hace
por el ID SVG. No conviertas los textos dinámicos en trayectos ni en imágenes;
los rótulos fijos deben tener otros IDs. Puedes omitir los campos que no uses.
Los datos generales corresponden al proyecto y los de título, número, escala
y fecha se concretan por plano.

Los índices internos de la memoria, los anejos del catálogo, RCDs, Justificación
de precios, Control de calidad, PPTP y Seguridad y Salud se limitan a los estilos
propios de cada documento.
En cada ODT, después de editar el contenido, utiliza **Herramientas →
Actualizar → Todos los índices**, o **Actualizar índice** en su menú contextual,
para recalcular las páginas sin incorporar títulos de otros anejos.
Los archivos antiguos necesitan regenerarse para recibir esta delimitación;
conserva antes cualquier edición manual.

### Tipo de proyecto y referencias normativas

En **Configuración → Tipo de proyecto y normas** puedes combinar obra civil,
edificación, instalaciones, industrial, sistemas/TI y otros ámbitos. Selecciona
expresamente las referencias aplicables: UNE 157001, ISO 21502, ISO 10006,
ISO 19650-1 (información BIM), ISO/IEC/IEEE 15288 e ISO/IEC/IEEE 29148.
Cada opción indica su edición y permite abrir la ficha oficial de UNE o ISO;
comprueba su aplicabilidad y las posibles actualizaciones antes de seleccionarla.
En los PDF y ODT de RCD, seguridad y salud, calidad, justificación de precios y
el PPTP se conservan los enlaces editados y se
vinculan las citas identificadas de legislación, UNE y NTP a sus fuentes
oficiales. Para una UNE sin año se usa la ficha de la única edición principal
vigente en el catálogo local; las referencias ambiguas o desconocidas no se
vinculan automáticamente. Para legislación sin ficha identificada se enlaza
una búsqueda por título en el BOE, no una disposición concreta. El catálogo no acredita vigencia ni obligatoriedad:
comprueba la edición, sus correcciones y el acceso al documento en la fuente.
En **Estructura documental**, el botón **Tipo de proyecto y normas…**, junto
al nombre del maestro, abre directamente esta pestaña sin perder la selección de documentos.

La vista previa muestra el texto que Estructura documental insertará justo antes
de la tabla de trazabilidad del nuevo ODM, con los ámbitos y las normas elegidos.
La redacción comienza con «Esta hoja tiene por objeto identificar los documentos
que integran el proyecto y llevar el registro de su edición, revisión y validación».
Una línea en blanco separa el párrafo del título de la tabla de trazabilidad.
Sin selecciones se incluye únicamente la explicación general del control documental.
No se declara automáticamente cumplimiento, obligatoriedad ni certificación.
Las selecciones se guardan en el proyecto, no como valores globales para los
siguientes proyectos. Los documentos ya generados no se modifican al cambiar
esta configuración: hay que regenerarlos, conservando antes las ediciones manuales.

#### Revisión de textos pendientes en el ODM

La casilla **Incluir macro de búsqueda de pendientes**, activada por defecto,
permite incluir o no la macro de revisión en los nuevos maestros. La opción se
guarda con la selección generada. Al desmarcarla no se añade la macro; las macros
que ya contenga la plantilla se conservan.
El índice no añade un enlace para iniciarla. Puedes ejecutar
**GestorPendientes.Main.ShowPending** desde el gestor de macros de LibreOffice;
abre una ventana flotante con todos los marcadores `[PENDIENTE: descripción]` del maestro y sus
subdocumentos vinculados, incluidas las tablas. Selecciona un aviso para ir al texto.
También reconoce los marcadores antiguos `[PENDIENTE DE CONCRETAR: ...]` y los de
configuración general. Puedes usar esta convención en documentos de otras herramientas.

Al sustituir o eliminar el marcador completo, el aviso desaparece automáticamente.
Si pertenece a un subdocumento vinculado, edita y guarda su ODT original y pulsa
**Actualizar vínculos y pendientes** en la ventana. Así se integran los documentos
generados por separado; no se vigilan automáticamente los archivos externos.
La revisión no modifica ni guarda los subdocumentos. En RCD, los campos sin completar
se generan sin el texto introductorio de su misma línea; los cumplimentados lo conservan.

La macro no se ejecuta al abrir el archivo: debes iniciar la revisión y permitir
macros solo si confías en el documento, según la seguridad habitual de LibreOffice.
No hace falta instalar una macro global ni reducir la seguridad. Los ODM existentes
no se actualizan automáticamente; regenerarlos reemplaza los documentos generados,
por lo que conviene conservar primero las ediciones manuales.

Antes de cada anejo, el maestro incluye una portada independiente con
«ANEJO Nº X» sin negrita a 26 pt y el nombre del anejo en negrita debajo a 32 pt,
alineados a la derecha. En el título del ODT, el número también aparece sin
negrita y el nombre en negrita.
Conserva el encabezado y el pie de la plantilla, con el rótulo del anejo y la
numeración de página. Estas portadas pertenecen al ODM, no al ODT enlazado:
se mantienen al actualizar o sustituir los textos de los anejos.
Después del texto de cada portada se inserta un salto de página y comienza
el documento vinculado. El índice del maestro referencia la página de la
portada; el texto del enlace sigue abriendo el ODT correspondiente. Cada plano
se enlaza a su PDF vacío de una página; el archivo original asociado se conserva
en la carpeta del plano.

Los maestros generados antes de esta corrección conservan sus vínculos anteriores.
Puedes corregirlos en LibreOffice o volver a generar la entrega, teniendo en
cuenta que la regeneración reemplaza los archivos generados, incluidos los
editados. La aplicación avisa antes de reemplazarlos en la carpeta elegida; los
archivos ajenos a la entrega no se sobrescriben. Cada destino conserva su propio
historial de generación en el registro guardado junto al proyecto.

Al arrancar, la aplicación abre el último proyecto utilizado si sigue disponible.
Si no existe, comienza sin proyecto; no abre automáticamente proyectos anteriores
ni archivos de ejemplo de su carpeta. Las bases de referencia se abren por separado.

- **Archivo → Nuevo proyecto**: introduce un nombre y comienza un presupuesto vacío.
- **Archivo → Importar presupuesto BC3…**: selecciona un BC3 de trabajo.
- **Archivo → Abrir proyecto JSON…**: abre un proyecto JSON guardado.
- **Archivo → Abrir proyecto colaborativo…**: abre una carpeta de proyecto compartido.
- **Archivo → Recuperar copia de seguridad…**: abre una copia como proyecto
  nuevo, sin sobrescribir el original.
- En **Archivo → Recientes** aparecen hasta cinco rutas utilizadas anteriormente.

Al importar un BC3, la app utiliza el JSON del mismo nombre si existe junto a él.
En caso contrario crea un JSON de trabajo en esa ubicación. Guarda copias de
seguridad de ambos antes de trabajar sobre información importante.

Los BC3 y JSON no se incluyen en la descarga del programa. Si al abrirlo no hay
datos, utiliza **Nuevo proyecto** o **Importar presupuesto BC3**.

## 2 bis. Abrir modelos BIM

En **Motor BIM → Abrir archivo IFC…** selecciona un archivo IFC. El cálculo de
las mallas se ejecuta en un proceso separado: si el motor geométrico falla,
se muestra un error y la aplicación permanece abierta.

El visor representa mallas trianguladas, pero todavía no dibuja ejes ni curvas
de alineaciones. El árbol permite consultar las alineaciones IFC 4.3; se avisa
si existen curvas no representadas o geometrías sin asociar a objetos. En ese
caso revisa la exportación IFC; un modelo sin mallas aparecerá vacío en 3D.
Si hay `GlobalId` duplicados, se avisa y los elementos afectados se identifican
por su id STEP en el visor. No se pueden incorporar sus mediciones hasta corregir
los identificadores en el IFC, para evitar vínculos ambiguos.
Si el motor no puede generar mallas para productos con superficies, aparece un
aviso para revisar sus posiciones, perfiles y geometría IFC.

## 3. Trabajar con capítulos y partidas

El panel del proyecto contiene capítulos y partidas. El panel de referencia
permite consultar bases de precios.

El botón con icono de árbol **Navegación por niveles**, junto al nombre del
proyecto, alterna entre la estructura completa y una vista de un solo nivel.
Permanece pulsado mientras esta última está activa. En ella, haz
doble clic en el código de un capítulo para ver sus subcapítulos y partidas directas;
después, en el código de un subcapítulo para ver sus partidas y en el de una
partida para ver sus recursos.
La flecha de regreso vuelve al nivel anterior. Para editar, selecciona una fila
y utiliza el botón **Editar**. La búsqueda filtra el nivel visible y sus
descendientes; los filtros de recursos siguen mostrando su listado global.
Esta navegación también está disponible para certificaciones en solo lectura.
En un presupuesto editable, haz doble clic en la columna **Texto** de un capítulo,
subcapítulo o partida para modificar ese texto en la propia tabla sin cambiar su
código. Confirma con **Intro** o cancela con **Escape**. El botón **Editar** sigue
abriendo el formulario completo de la partida o del capítulo.
En la barra principal hay botones independientes para añadir capítulo o
subcapítulo, partida, mano de obra, maquinaria, material y otros recursos.
Al seleccionar un capítulo, su botón crea un subcapítulo, que se conserva
aunque no tenga partidas. En la navegación por niveles también lo crea dentro
del capítulo abierto, incluso sin seleccionar ninguna fila. Fuera de un capítulo
y sin ningún capítulo seleccionado, crea un capítulo en el nivel exterior.
Los recursos se añaden a la descomposición de la partida seleccionada y su
coste recalcula el precio directo y los costes indirectos. Si la partida tenía
un precio sin descomposición, se solicita confirmación antes de sustituirlo.
**Otros** permite elegir entre auxiliar y porcentual; el porcentaje se calcula
sobre los recursos anteriores y requiere que exista al menos uno.
También puedes añadir o eliminar elementos con el botón derecho sobre una fila;
al añadir un capítulo sobre un capítulo seleccionado se crea un subcapítulo.
Una partida nueva se inserta después de la partida seleccionada.

El panel de referencias tiene el mismo botón de navegación por niveles. En la
vista completa, haz doble clic en una rama para desplegarla o contraerla; el
doble clic en una partida la añade al presupuesto. En la vista por niveles,
el doble clic abre el siguiente nivel y la flecha de regreso vuelve al anterior.
Usa **Añadir referencia** para copiar una partida o un capítulo seleccionado.
Los anchos de todas las columnas de referencias se pueden ajustar manualmente.
Una partida se incorpora al capítulo o subcapítulo seleccionado en el
presupuesto; si hay una partida seleccionada, se incorpora en su misma
ubicación. Sin selección se añade al final, fuera de los capítulos.
Los subcapítulos sin unidades de obra, tampoco en sus niveles descendientes,
aparecen con fondo rojo pastel.
Pulsa el icono **Separar base de referencia** en la cabecera para trabajar con
ella en una ventana independiente. El icono **Integrar base de referencia** o
cerrar esa ventana devuelve el panel a la ventana principal sin perder su estado.

Al crear, duplicar o incorporar partidas desde una base de referencia o un
presupuesto BC3, el resumen y la descripción se convierten a mayúsculas.
También se aplica a las partidas generadas de RCDs y transporte. Se conservan
los códigos, unidades y datos originales de las bases; abrir un proyecto JSON
existente no cambia sus textos.

1. Añade una base desde **Archivo → Añadir base de referencia BCCA…**.
   Las tres últimas bases usadas se conservan en **Archivo → Bases de
   referencia recientes** para poder abrirlas de nuevo. La lectura se realiza
   en segundo plano y conserva una copia en `%LOCALAPPDATA%\Gestor de
   Proyectos\bases_referencia`. Si no se puede leer el original, puedes elegir
   abrir la última copia local; se identifica como tal y puede estar
   desactualizada. Reabre la base cuando se restablezca el acceso para
   actualizarla.
2. Localiza una partida en la referencia y añádela al presupuesto con la flecha
   hacia la izquierda o arrastrándola al proyecto. Si seleccionas un capítulo,
   la flecha o el arrastre incorporan el capítulo con todas sus partidas.
   Al seleccionar una fila, el cuadro situado debajo de la base muestra su
   descripción, precio, rendimiento y, si la tiene, su descomposición.
3. Usa **+** para elegir entre añadir un capítulo o una partida manual. La
   partida se añade al capítulo seleccionado; si no hay selección, se utiliza
   el último capítulo. Usa **×** para eliminar la selección.
   También puedes hacer clic derecho en una fila del presupuesto para añadir
   una partida junto a ella, añadir un capítulo después del actual o eliminar
   la selección tras confirmar. En un subcapítulo, la eliminación afecta solo
   a sus partidas dentro del capítulo seleccionado.
4. Las flechas **↑** y **↓** cambian el orden y permiten pasar una partida
   entre capítulos, subcapítulos y la zona situada fuera de los capítulos.
   Con el foco en el árbol del presupuesto, estas mismas teclas mueven la
   partida seleccionada. **Supr** elimina una partida sin confirmación y
   permite deshacer; para capítulos y subcapítulos pide confirmación.
   Con el foco en el árbol de referencia, **←** incorpora la partida seleccionada.
5. Selecciona una partida para consultar sus mediciones, descripción y recursos.
6. Selecciona un capítulo y usa **✎** para cambiar su nombre; selecciona una
   partida y usa el mismo botón para editar sus datos.
7. Usa **⧉** para duplicar la partida seleccionada. La copia conserva sus datos
   técnicos, aparece justo debajo con un código terminado en `*` y se resalta en
   amarillo: debes modificarla y revisarla manualmente; elimina `*` cuando
   hayas terminado. La planificación y las certificaciones no se copian.

La columna **Tipo** permite modificar la naturaleza de partidas y recursos.
Revisa los tipos porque intervienen en los listados de materiales y precios.
Al pasar el ratón por los botones se muestra su ayuda.

El total del presupuesto aparece a la derecha de la barra azul y siempre
corresponde al proyecto completo. El buscador situado bajo el panel del proyecto
filtra por código, resumen y descripción; **Esc** borra la búsqueda.

Junto a editar y duplicar, **↕** expande o contrae todos los capítulos y partidas.
En la cabecera azul del presupuesto, alineados con los filtros de las bases de
referencia, los botones **⚙**, **♟** y **▧** muestran maquinaria, mano de
obra y materiales en una tabla con una fila por recurso. El capítulo y la unidad
de obra aparecen en columnas a su izquierda, en vez de en filas superiores.
Solo un filtro de naturaleza puede estar activo; pulsa otra vez para desactivarlo
y recuperar el árbol de capítulos y partidas.
Puedes combinarlo con el buscador. Estos controles solo cambian la vista:
no alteran el presupuesto ni sus importes.

El botón de flecha de la barra de acciones oculta o muestra el panel de
referencia. Al volver a mostrarlo se restablece la división al 50 % sin tener
que minimizar ni maximizar la ventana.

Sobre el marco de las bases de referencia aparecen también **⚙**, **♟** y **▧**.
Estos filtros son independientes de los del proyecto y se combinan con el
buscador de la referencia. Muestran una fila por uso del recurso, con la base,
el capítulo y la unidad de obra a su izquierda, incluidos los recursos de
descomposiciones todavía sin desplegar. Los recursos sin capítulo o partida
se muestran con ese contexto vacío. Se muestran hasta 500 resultados;
acota la búsqueda si se alcanza ese límite. Pulsa de nuevo el filtro activo
para volver al árbol habitual.

Para copiar un precio básico (material, maquinaria o mano de obra), selecciona
la partida de destino en tu presupuesto y el recurso en la referencia; pulsa
la flecha hacia la izquierda e introduce su cantidad por unidad de obra.
También puedes arrastrarlo sobre la partida o uno de sus componentes.
Se copia al descompuesto con su código, unidad, descripción, tipo y precio,
sin modificar la base original. Si el código ya existe en esa partida, edita
su cantidad en lugar de añadirlo otra vez.

En la pestaña **Descomposición**, selecciona un recurso y pulsa **Editar** o
haz doble clic sobre él. Puedes modificar su unidad, descripción, cantidad y
precio; en los recursos porcentuales se edita el porcentaje y su precio se
calcula automáticamente. Los cambios afectan solo a esa partida, no a la base
de referencia ni a otras partidas. El precio de la unidad de obra y los costes
indirectos se recalculan, se guardan en el proyecto y se usan en los informes.
Las líneas calculadas de redondeo y costes indirectos no se pueden editar.
La edición admite **Deshacer**.

## 4. Editar las mediciones

1. Selecciona una partida del presupuesto.
2. Abre la pestaña **Mediciones**.
3. Pulsa una celda de descripción, unidades, longitud, anchura, altura o K.
4. Escribe el valor y pulsa **Enter**, o sal de la celda para confirmarlo.
5. Pulsa **Esc** para cancelar la edición.

Puedes escribir decimales con coma o punto. El parcial se calcula automáticamente
y no se edita directamente. Las dimensiones vacías se omiten en el producto.
K multiplica el resultado; su valor neutro es 1.

**Añadir medición** crea una línea; **Eliminar medición** borra la seleccionada.
Cada cambio actualiza la cantidad e importe de la partida y los totales del
capítulo y presupuesto. Después guarda el proyecto.

La pestaña **Texto de la partida** permite editar su descripción extensa.
En **Descomposición**, el doble clic permite editar los recursos de la partida.

## 5. Configurar los informes

Abre **Archivo → Configuración…** y completa:

- Título del proyecto, en el apartado **Proyecto** al comienzo de la pestaña
  **Informes**. Se aplica al pulsar **Guardar informes**, actualiza el encabezado
  y los informes y se conserva en el JSON del proyecto. No puede estar vacío y
  no se utiliza como título predeterminado para nuevos proyectos.
- Autoría, cargo o titulación, entidad y servicio. Son campos independientes.
  Escribe un autor por línea
  para incluir varios. Desmarca **Mostrar en los
  documentos** junto a la autoría para ocultar los nombres al generar informes.
  Los nombres se conservan en el proyecto; al volver a marcar la casilla,
  aparecen de nuevo bajo el cargo en el bloque de firma común de PDF y ODT.
  Este bloque no aplica una firma digital al archivo.
- Expediente de la plantilla. Puedes situar `{{expediente}}` y `{{título}}`
  (también se admite `{{titulo}}`) en la cabecera o el pie de la plantilla ODT;
  se sustituyen respectivamente por este valor y el título del proyecto en los
  informes PDF y ODT.
- Localidad y texto de firma o fecha.
- Empresa constructora y responsable de la empresa constructora. En ambos
  informes de certificación aparecen el responsable, la empresa y el texto de
  firma o fecha (por defecto, «Fecha y firma electrónicas»), a la izquierda de
  la firma de la administración.
- Costes Indirectos (%): recargo sobre el precio directo de todas las partidas.
- Gastos generales, beneficio industrial e IVA.
- Baja de adjudicación para certificaciones.
- Divisa del proyecto: EUR, USD, GBP, CHF, CAD, AUD o una personalizada.
  Esta opción cambia el símbolo o código mostrado, pero no convierte importes;
  comprueba que los precios de entrada y de las bases de referencia usan la
  misma divisa.
- Al guardar informes, el selector ofrece ODT editable por defecto y permite
  elegir PDF. El diálogo utiliza el idioma seleccionado en las preferencias.
- La ruta de una plantilla ODT que aporta la cabecera y el pie de todos los
  informes de presupuesto y certificaciones. Pulsa **Examinar…** para elegir
  el archivo. Si se deja vacía, no se añade ninguna cabecera ni pie de plantilla;
  se conservan los títulos, rótulos de columnas y números de página generados
  por cada informe. Esta opción no afecta a exportaciones Excel, CSV ni al
  diagrama de Gantt.

En el pie de la plantilla, `{{capitulo}}` o `{{capítulo}}` se sustituye por el
nombre del informe o de su sección, y `{{no_pagina}}` o `{no_pagina}` por el
número de página. Se admiten mayúsculas y la variante `página` con tilde; en ODT
el número es un campo automático.

Las líneas horizontales definidas como bordes de párrafo en la cabecera o el
pie de la plantilla también se incluyen en los informes PDF y ODT, conservando
su grosor, color y trazo (continuo, discontinuo, punteado o doble).

En cabeceras con una tabla de título y logo, las tablas más anchas que el
espacio imprimible se ajustan conservando la proporción entre columnas.
Si el logo está anclado al título pero desplazado sobre otra celda vacía,
se coloca dentro de esa celda para evitar que estreche el título o se salga
de la tabla. La plantilla ODT original no se modifica.

Los informes de presupuesto y certificación se generan en A4. El informe de
planificación utiliza A3 horizontal, con márgenes exteriores de **2,5 cm en los
cuatro lados**; los planos de Seguridad y Salud admiten A4 o A3 según la selección.
La cabecera y el pie quedan dentro de esos límites;
el cuerpo reserva espacio adicional para no invadirlos. Las columnas se
ajustan al ancho disponible.

El ODT utiliza las fuentes, tamaños, interlineados, sangrías y alineaciones
del PDF como valores iniciales de sus estilos editables. También reproduce
las bandas de capítulo, las columnas, las cabeceras repetidas y los saltos
de capítulo y cuadro de precios. La paginación puede variar al editar texto,
cambiar estilos o abrir el documento con otras fuentes o procesadores.

El logo se repite en la cabecera de todas las páginas, incluidas las páginas
de continuación, ajustado al espacio de la plantilla sin recortes ni deformación. La altura de
la cabecera se adapta al logo. Junto al nombre del proyecto se muestra
`· dd/mm/aaaa` con la fecha de generación del informe.

En **Mediciones**, la medición total queda alineada bajo la columna
**Parcial**, con la unidad inmediatamente a su derecha.

En el listado de elementales (**Materiales**), los grupos reúnen códigos
con los mismos tres primeros caracteres. Sus subtotales se destacan en
negrita y con el mismo fondo azul grisáceo que los capítulos, en PDF y ODT.

Los recursos porcentuales del BC3 se calculan sobre el coste acumulado de los
componentes anteriores, redondeando cada coste a céntimos con redondeo
comercial. Los ajustes pequeños de precisión se muestran como **Ajuste de
redondeo**, conservando el precio unitario importado; las discrepancias mayores
siguen siendo visibles. Los porcentajes sin ningún recurso base se consideran
un desglose pendiente: se conserva el precio de la partida sin inventar costes.
El porcentaje de costes indirectos de Configuración es adicional al precio
importado y se aplica una sola vez; cambiarlo no acumula recargos anteriores.
En el cuadro de precios 2 aparece en una línea independiente **Costes
indirectos (porcentaje %)** con su importe, sin agruparse con el resto de costes.

Los informes ODT asignan estilos de párrafo por función: `ReportTitle`,
`ProjectTitle`, `ReportBody`, `Heading1`–`Heading3`, `ChapterTitle`,
`PriceSectionTitle`, `AuxiliaryTitle`, `TableHeader`, `TableText`, `TableTotal`,
`TableItemTitle`, `ItemDescription`, `AmountInWords`, `ReportNote`,
`Justification`, `Signature`, `SignatureNote` y `FooterText`.
En LibreOffice Writer, abre **Estilos** (F11), modifica el estilo que quieras y
se actualizarán todos los textos del documento que lo utilicen. Las variantes
terminadas en `Right` heredan el estilo correspondiente y alinean los números
a la derecha. Los fondos y bordes se modifican por separado en las propiedades
de las tablas y sus celdas.

Los porcentajes deben estar entre 0 y 100. **Guardar** conserva los valores como
configuración inicial para nuevos proyectos y dentro del proyecto actual.
Los proyectos ya guardados mantienen su configuración propia.

Si los costes indirectos son distintos de cero, cada partida muestra una línea
«Costes Indirectos» en su detalle, descompuestos e informes, y su precio e importe
incluyen el recargo. También se aplica a partidas nuevas y sin descomposición.
Al cambiar el porcentaje se conserva el precio directo, sin acumular recargos;
al volver a cero se elimina la línea y se recupera el precio sin recargo.
Con el recargo activo, el formulario de edición solicita el **Precio directo**;
los costes indirectos se calculan automáticamente y se modifican desde configuración.

Los gastos generales y el beneficio industrial se calculan sobre el presupuesto
de ejecución material (PEM). El IVA se aplica después de sumar ambos.
En certificaciones, se descuenta primero la baja de adjudicación y después se
aplica el IVA. La baja no altera el presupuesto base de licitación del informe
de presupuesto.

## 6. Guardar

Usa el botón **Guardar** o **Ctrl+S** para actualizar la carpeta colaborativa.
**Archivo → Guardar como proyecto colaborativo…** abre siempre el selector para
elegir carpeta, aunque el proyecto ya tenga una ruta. Tras guardar correctamente,
esa será la ubicación utilizada por **Guardar** y **Ctrl+S**. Cancelar el selector
no cambia el proyecto ni su ruta.
La carpeta conserva por separado partidas, capítulos, planificación,
certificaciones y configuración de informes. Los JSON históricos siguen
abriéndose con **Abrir proyecto JSON…**.
Al abrir un proyecto válido se genera una copia ZIP comprimida junto al archivo
o carpeta del proyecto. En los guardados posteriores se crea otra si el
contenido cambió y han pasado 15 minutos desde la última; se conservan las 20
últimas versiones. Para
recuperarla, usa **Archivo → Recuperar copia de
seguridad…**, selecciona el ZIP y confirma; se restaura en otra ruta y el
original no se reemplaza. Las copias colaborativas incluyen los datos del
proyecto y sus bibliotecas, pero excluyen los archivos temporales de presencia.
Las modificaciones que aún no se han guardado no se incluyen en la copia.

En **Colaboración** puedes abrir proyectos compartidos, crear la carpeta,
cambiar su contraseña y copiar las bibliotecas del proyecto. La contraseña
cifra los JSON y las bibliotecas con AES-256-GCM; no se almacena junto al
proyecto. Los usuarios deben introducirla al abrirlo.

Cada usuario configura su apodo en **Archivo → Configuración → Colaboración**.
La ventana principal muestra el número de personas activas y sus apodos.

El indicador solo aparece cuando hay dos o más personas activas. Usa un icono
de usuarios y muestra los apodos; al situar el cursor se añade el equipo.

Si otra sesión ha añadido partidas o capítulos desde que abriste el proyecto,
un guardado desactualizado puede detenerse con un aviso de cambios externos para
evitar eliminarlos. Recargar desde ese aviso descarta los cambios locales no
guardados; cancela la recarga si necesitas conservarlos.

En **Archivo → Configuración → Bibliotecas y diccionarios** se elige la fuente
de cada biblioteca, catálogo y conjunto de planos. Por defecto se usan los
recursos incluidos, también en proyectos compartidos; las copias guardadas
antiguamente dentro de un proyecto no se seleccionan automáticamente.
Para compartirlos, selecciona un ZIP externo accesible para cada equipo y
guarda la configuración. **Detectar ZIP en una carpeta…** reconoce por nombre
las copias distribuidas, muestra las fuentes encontradas antes de aplicarlas y
mantiene sin cambios las demás. Solo busca en la carpeta elegida, no en sus
subcarpetas; los cambios se confirman con **Guardar**. Los ZIP de catálogos deben contener en su raíz los
mismos nombres de archivo que los recursos incluidos. Una carpeta `docs` de
PPTP configurada en versiones anteriores sigue siendo válida. Cierra y vuelve
a abrir las herramientas que ya estuvieran abiertas para cargar las nuevas fuentes.

Las fichas editadas desde sus herramientas conservan su control de revisiones
en el ZIP seleccionado. Los catálogos CSV, JSON, SQLite, CPV y los planos no
disponen de ese historial de fichas: conserva sus versiones con el sistema de
archivos compartido. Documentación SDA puede vincularse como carpeta o como ZIP
editable, sin incluir una biblioteca municipal con la aplicación. La detección
reconoce el nombre `Biblioteca SDA.zip`; también se puede elegir otro nombre.
El ZIP contiene `Datos`, `Plantilla` e `Historial`, admite una carpeta raíz
exterior y se bloquea mientras esté abierto para evitar ediciones simultáneas.
Las tarifas, facturación e historial se guardan en el ZIP; los documentos ODT
generados siguen en la carpeta de salida elegida. Tras editar una plantilla de
un ZIP, cierra el editor y pulsa **Guardar plantilla en ZIP**. Los documentos
antiguos que estén dentro del ZIP se abren como copias temporales.

El **BC3 es el presupuesto de origen**: se lee, pero no se reescribe al guardar.
La **carpeta colaborativa es el proyecto de trabajo**: para continuar otro día,
ábrela desde **Abrir proyecto colaborativo…**. Guardar no exporta un BC3 actualizado.

No hay autoguardado general. La barra muestra **Cambios sin guardar** o
**Sin cambios pendientes**. Al importar un BC3 se crea una carpeta inicial;
algunas herramientas y la configuración también guardan al pulsar sus botones de
guardado. El resto de las ediciones queda en memoria hasta guardar el proyecto.

Los cambios de celda deben confirmarse con **Intro** (o cancelarse con **Escape**)
antes de guardar. Al cerrar la app o cambiar de proyecto,
si quedan cambios pendientes, puedes guardarlos, descartarlos o cancelar el cierre.
El guardado no sobrescribe el BC3 original.

Las copias de seguridad de proyectos se guardan en una carpeta `.<nombre>.backups`
junto al proyecto. Su ruta aparece en **Archivo → Configuración → Copias de seguridad**.
Al abrir y en guardados posteriores se crea una copia si hay cambios y han pasado
al menos 15 minutos desde la anterior; se conservan hasta 20 versiones. El BC3 de
origen permanece intacto. Las bibliotecas SDA externas no se incluyen en estas
copias de proyecto y deben respaldarse por separado.

### Deshacer

El botón **Deshacer** o **Ctrl+Z** revierte hasta las últimas **50 acciones**:
altas, bajas, duplicados, movimientos, ediciones de partidas, mediciones,
descompuestos, descripciones, tipos, configuración y cambios comunicados por
las herramientas. No guarda automáticamente ni revierte archivos ya escritos.
Puedes deshacer incluso después de guardar; para conservar ese estado debes
guardar de nuevo. El historial se reinicia al crear o abrir otro proyecto y
no se conserva al cerrar la aplicación. No hay botón Rehacer.

Al deshacer se cierran las ventanas de herramientas y configuración para que no
sigan editando partidas anteriores; puedes volver a abrirlas con el estado
restaurado. Las preferencias globales (por ejemplo, idioma y configuración inicial
para nuevos proyectos) y los informes exportados no forman parte del historial.

Las partidas importadas o copiadas conservan en el proyecto sus descompuestos,
incluidos los auxiliares y recursos anidados, con sus precios y descripciones.
Después de guardar, los informes no necesitan las bases de referencia ni el BC3
de origen. Si falta algún recurso en la partida incorporada, el programa avisa
al guardar para evitar un proyecto incompleto.

## 7. Generar presupuestos e informes

En el menú **Informes** de la ventana principal están:

| Opción | Contenido |
| --- | --- |
| Mediciones | Capítulos, código, unidad, resumen, descripción, desglose de mediciones y medición total, sin precios ni importes |
| Cuadro de precios 1 y 2 por capítulos | Precio unitario y cuadro agrupado de costes por capítulo |
| Descompuestos | Recursos y rendimientos de cada partida |
| Materiales | Materiales utilizados, cantidades acumuladas e importes |
| Precios Auxiliares | Descomposición de auxiliares empleados |
| Presupuesto mediciones | Partidas, líneas de medición e importes; título «PRESUPUESTO Y MEDICIONES» |
| Presupuesto resumen | Capítulos, PEM, GG, BI, IVA y presupuesto de licitación |

El informe **Presupuesto mediciones** omite los antiguos avisos automáticos de
revisión de partidas de Seguridad y Salud, sin modificar las descripciones
guardadas ni las redactadas por el técnico.

Selecciona el tipo de informe, el formato ODT o PDF y su destino. Al terminar,
el programa intenta abrirlo con la aplicación asociada. Si no puede abrirlo,
indica dónde ha quedado guardado.

Desde **Archivo → Exportar** puedes guardar el presupuesto en BC3 o elegir
**Exportar informe económico a ODS…** o **a CSV…**. Estas dos opciones abren
un selector con los informes económicos y recursos disponibles.
Los ODS incluyen cabeceras y anchos de columna. Las hojas de mediciones y
descompuestos presentan capítulos azules, importes amarillos y bloques por
partida. Sus fórmulas recalculan parciales, cantidades e importes al editar
los factores o recursos; los precios de los recursos porcentuales se exportan
con su valor efectivo y pueden editarse. Si el total guardado difiere del
desglose, se añade una fila de ajuste para conservarlo. Los demás informes
utilizan bandas de color suaves y cifras numéricas editables.
Los CSV usan punto y coma y UTF-8;
si un informe contiene varias hojas, se incluyen consecutivamente, con una
columna «Hoja» que identifica sus filas y una cabecera para cada hoja.
El BC3 contiene los capítulos, partidas, mediciones y descomposiciones del
presupuesto; los códigos repetidos se renombran para evitar conflictos. No
sustituye al proyecto guardado, que conserva también sus demás datos. El BC3
usa codificación ANSI y avisa si hay caracteres o delimitadores incompatibles
o si falta algún recurso necesario para la descomposición.

Los informes no inventan precios ausentes. Si falta un recurso, carga su base de
referencia o completa los precios necesarios antes de volver a generarlo.

### Aseguramiento de la calidad

En **Redacción → Aseguramiento de la calidad**, justo antes de
**Justificación de precios**, revisa las propuestas por unidad de obra.
Puedes añadir ensayos manualmente y cambiar el número, la frecuencia
y el criterio de aceptación. Para frecuencias simples como «1 cada 500 m² o
fracción», la cantidad se calcula a partir de la medición de la UO, redondeando
por exceso; en intervalos como «1 cada 100-250 m³» se usa el valor más exigente.
La unidad de la frecuencia debe coincidir con la de la UO. La acción **Completar
propuestas y recalcular cantidades** sustituye las cantidades existentes, también
en filas desmarcadas. Si no se puede calcular una frecuencia, se propone
provisionalmente 1. Para los controles de amasadas de hormigón se estima una
entrega de 6 m³ por ensayo; si la UO está en m², se utiliza el espesor indicado
expresamente. Una entrega no equivale necesariamente a una amasada: comprueba
lotes, frecuencia, espesor y transporte. La explicación aparece al situar el
cursor sobre el número y se conserva en el anejo y el presupuesto. Todas las
propuestas deben contrastarse con el pliego y la normativa aplicable.
Algunos ensayos cuantificables de controles PAC se ofrecen por separado y
desmarcados, indicando el control de origen. Revisa las condiciones y evita
duplicar su alcance o precio si también incluyes la ficha PAC completa.
Las unidades generadas de Seguridad y Salud no se proponen automáticamente
como unidades de obra para el plan de calidad.

Algunas filas con precio vacío reciben una estimación orientativa en euros
basada en tarifas públicas o partidas revisadas de las bases BCCA Andalucía
2023, Extremadura 2025 y Comunidad de Madrid 2024, área 1. Los importes de
Madrid y Extremadura no son precios locales de Andalucía. Pasa el cursor por el precio para consultar la fuente,
componentes y exclusiones: ciertos paquetes cubren solo parte del control.
Son referencias históricas o sin fecha; confirma tributación, desplazamientos,
alcance y precio actual. Las demás filas quedan pendientes.
No se sustituyen precios existentes ni se modifican partidas ya insertadas;
una revisión guardada que reciba una estimación deberá confirmarse de nuevo.

**Confirmar revisión** registra el plan para guardarlo con el proyecto. El botón
**+ Insertar ensayos en el presupuesto** exige precios directos positivos, usa el
capítulo existente de **Control de Calidad** o lo crea, y se desactiva tras insertar.
La acción no guarda el archivo del proyecto: utiliza **Guardar** para conservar
los cambios. Para rehacer la inserción, retira primero las partidas generadas.

**Consultar precios BCCA para la fila…** permite buscar y seleccionar una partida
del capítulo 18 de la BCCA 2023. El instalador la incluye; al ejecutar desde el
código fuente debe estar disponible en `tools/BCCA2023_V02.bc3`. Las coincidencias son orientativas:
comprueba su alcance y precio, especialmente si una propuesta solo cubre parte
del control. Si no hay propuestas, puedes buscar por palabras o código. Solo se
ofrecen partidas positivas por unidad (`u` o `ud`), no precios por superficie o volumen; los
precios existentes se sustituyen únicamente con confirmación. La referencia de
la partida seleccionada se guarda con la revisión y se incorpora a la descripción
de la partida generada. Los precios están en euros y deben actualizarse si procede.

**Editar fichas del anejo…** abre los nueve apartados editables con historial.
En la ficha «05_ensayos.md», el bloque informativo «Datos de controles
genéricos» permite editar los campos mostrados en el detalle de cada ensayo.
Las bibliotecas anteriores sin ese bloque utilizan los datos distribuidos.
**Generar anejo…** exporta en PDF u ODT una matriz de controles por unidad de
obra, con identificadores propios del proyecto, criterios, frecuencias, cantidades,
registros y fuentes disponibles. La matriz y las fichas técnicas solo incluyen
las filas marcadas; solo estas se incorporan al presupuesto.
Tras generar el anejo, puedes aceptar la incorporación de las filas marcadas
al presupuesto; se reutiliza el capítulo de control de calidad existente o se
crea uno nuevo y el anejo se actualiza con el importe incorporado. Si faltan
precios en filas marcadas, se indican los controles afectados y se selecciona
el primero: complétalos, confirma de nuevo la revisión y utiliza **Insertar
ensayos en el presupuesto**. Después vuelve a generar el anejo para reflejar el
importe y guarda el proyecto.
Los controles y sus cantidades deben contrastarse y aprobarse técnicamente.
Si cambia una unidad, actualiza y confirma de nuevo la revisión antes de generar.
Las fichas técnicas relacionadas se incluyen únicamente para los controles
vinculados a unidades de obra; su consulta no añade ensayos al plan.
En ellas se identifican los controles vinculados mediante los mismos códigos;
los parámetros, criterios y actuaciones deben verificarse frente al proyecto
y la normativa aplicable.
En bibliotecas personalizadas antiguas, los nuevos apartados dinámicos se
añaden al final de las fichas 8 y 9 si no tienen marcadores, sin modificar su
texto editable. El marcador anterior de propuestas se sustituye por la matriz;
los demás textos o tablas antiguos personalizados se conservan.
El importe y el porcentaje sobre el PEM se calculan con las
partidas incorporadas; el intervalo orientativo no se usa para fijar precios.

## 8. Estimar residuos de construcción y demolición (RCDs)

En el menú **Redacción**, **PPTP** y **Seguridad y salud** llevan la indicación
**(BCCA · Junta de Andalucía)**: sus bibliotecas y correspondencias automáticas
están basadas en esa clasificación de precios. No debe suponerse una
correspondencia automática con códigos de otras bases. Esta indicación no bloquea
la apertura de las herramientas ni modifica el presupuesto.

Si el presupuesto importado ya tiene un capítulo de gestión de residuos, RCDs
o escombros no creado por la herramienta, **Redacción → RCDs** permite
abrir la ventana, pero protege ese capítulo al intentar guardar una estimación.
No se recalculan sus importes ni se crea otro capítulo.
Lo mismo se aplica a **Redacción → Seguridad y salud** si existe un capítulo
externo de seguridad y salud, seguridad e higiene o prevención de riesgos.

Los capítulos generados por el programa mantienen su herramienta habilitada.
Al abrirlos desde el proyecto JSON, RCDs recupera sus datos de cálculo y marcas;
Seguridad y Salud recupera la propuesta aceptada, incluidas las partidas
desmarcadas y el porcentaje. Abrir la ventana no vuelve a calcular ni modifica
el presupuesto. En JSON antiguos sin la revisión de Seguridad y Salud, se
muestran las partidas generadas ya guardadas en el presupuesto, sin consultar
de nuevo la matriz. Para aplicar cambios hay que aceptarlos o guardarlos
expresamente en la herramienta.

En la pestaña **Centros asistenciales**, **Selección SICESS** permite buscar y marcar centros del
catálogo SICESS local. La selección se guarda como copia en el proyecto y se
añade al texto o a la tabla asistencial ya elegidos, sin sustituirlos. Usa
**Actualizar catálogo** para leer de nuevo la base y guarda el proyecto.
El catálogo distribuido puede ser parcial; la ausencia de un centro no indica
que no exista. Verifica dirección, teléfono, disponibilidad y capacidad de
atención urgente antes de incorporarlo al estudio.

La ordenación prioriza el municipio de la obra y, cuando hay datos, muestra
distancias aproximadas entre municipios a partir de las coordenadas de las
instalaciones del catálogo local RCD y, si no hay, de coordenadas municipales
de GeoNames. No son distancias al centro ni rutas; los municipios sin
coordenadas aparecen como **Sin datos**. Configura los municipios del proyecto.
Las coordenadas de reserva son una adaptación del extracto de España de
[GeoNames](https://www.geonames.org/), descargado el 26/11/2026 y cruzado con
los códigos municipales de la aplicación; se distribuyen bajo
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), sin garantía.
En **Datos manuales** puedes abrir el registro SICESS y elegir **Texto libre**
para pegar la información directamente, o
**Tabla SICESS** para rellenar los campos de cada centro. El botón **+** añade
otro centro; selecciónalo en la lista para editarlo y utiliza **Eliminar** para
quitarlo.

La tabla conserva todos los campos SICESS y genera un resumen con el nombre,
la dirección y el teléfono de cada centro. **Pasar tabla a texto** muestra ese
resumen en Texto libre para revisarlo o modificarlo; pide confirmación antes de
sustituir texto existente. Al aceptar la propuesta se conservan ambos modos,
las fichas y el texto final del modo seleccionado en el proyecto. Guarda después
el proyecto JSON para recuperarlos en la siguiente sesión. Abrir la ventana o
cambiar de pestaña no modifica las partidas del presupuesto.

En la pestaña **Planos** puedes ver las fichas gráficas de Seguridad y Salud:
selecciona una fila para ver su vista previa y marca las que quieras incluir.
Los proyectos nuevos no preseleccionan fichas: corresponde al técnico revisar y
elegir las adecuadas. Se respetan las selecciones de proyectos guardados con
versiones anteriores. Las decisiones y el formato se guardan con el proyecto.
En un estudio básico (EBSS), los planos solo se exportan si marcas **Incluir los
planos seleccionados también en el estudio básico**; esta opción está desactivada
por defecto y no borra las fichas seleccionadas para un estudio completo.

El tipo de estudio depende de los criterios revisados en la primera pestaña.
El ESS incluye memoria, planos, pliego, mediciones y presupuesto, utilizando las
partidas reales del capítulo de Seguridad y Salud del presupuesto, incluidas las
añadidas manualmente. Las mediciones y el presupuesto usan el estilo de los
documentos presupuestarios generales, con una tabla por documento y únicamente
los capítulos de Seguridad y Salud. El detalle de medición figura en la primera
tabla; la segunda recoge cantidades, precios e importes. Si ya existe un capítulo
reconocido, generar el informe no
recalcula sus partidas; si no existe, se debe crear uno. Si no se han seleccionado
fichas, el documento de planos se señala como pendiente. Las fichas tipo no
sustituyen el plano específico de implantación y señalización: debe incorporarse
al proyecto y revisarse técnicamente.

El EBSS genera una memoria más breve con normativa revisada, riesgos y medidas
por unidad, emergencias, servicios ocultos, recursos preventivos y previsiones
para trabajos posteriores, sin pliego ni documentos propios de mediciones y
presupuesto. Puede generarse sin crear un capítulo presupuestario de Seguridad y
Salud. En ambos casos corresponde al técnico completar y verificar el estudio y
su adecuación a la obra y a la normativa aplicable.

Con **Añadir ficha SVG…** puedes incorporar una copia a tu biblioteca personal,
disponible para otros proyectos. El título se toma del nombre del archivo. El
SVG debe ser autónomo, sin recursos enlazados externos, y no superar 16 MB;
no se modifica el original. En la versión instalada la biblioteca se guarda
en la carpeta de datos de la aplicación del usuario, y en desarrollo en
`tools/redaccion/safety_health/fichas_planos`. Si trasladas el proyecto a otro equipo,
copia también esa biblioteca: si falta una ficha que debe exportarse, el programa
lo indicará y no generará un estudio incompleto.

Al generar el estudio en PDF u ODT se añaden los planos como imágenes de página
completa: una ficha en cada A4 vertical o hasta dos fichas A4 en cada A3
horizontal. Los planos A3 de la biblioteca ocupan un plano A3 completo y pueden
combinarse con las fichas A4 en el mismo estudio; para incluirlos hay que
seleccionar el formato A3.
Configura previamente la carpeta de cajetines en los ajustes del proyecto. El
cajetín A4 debe reservar la banda inferior y el A3 la banda derecha; los SVG
se ajustan proporcionalmente al papel. Se rellenan los campos identificados
del cajetín con los datos disponibles, la fecha de generación, el número y
título del plano y la escala «S/E»; los campos que no existan en el SVG no se
añaden. El título del proyecto se reparte en dos líneas cuando es necesario y,
si aún es demasiado largo, se reduce su tamaño. Reserva espacio para ambas
líneas en el cajetín; si el campo define un área rectangular de texto, se usa su
anchura para el ajuste. Los SVG originales no se modifican. En las fichas incluidas se han
oscurecido los trazos de bajo contraste; se conserva la atribución de sus autores.
Revisa la disposición, legibilidad y contenido preventivo antes de utilizar el estudio.

En **Editar biblioteca de fichas...**, tanto en PPTP como en Seguridad y Salud,
se resaltan en verde las fichas vinculadas al proyecto y todas las carpetas
que las contienen. En PPTP se utilizan las asignaciones seleccionadas del
asistente, incluidas las manuales. En Seguridad y Salud se señalan las fichas
cuya clasificación coincide con las partidas del presupuesto y los materiales
y maquinaria presentes en sus descomposiciones; no se incluye personal.
Si vuelves a pulsar el botón con el editor abierto, las marcas se actualizan
sin descartar el texto que estés editando.

Los bloques delimitados por una línea con `"""` al principio y otra igual al
final aparecen en un panel amarillo editable de **Referencia (no se exporta)**, separado
del editor blanco **Prescripciones de la ficha**. Ambos paneles tienen su propia
barra de desplazamiento y su altura puede ajustarse arrastrando el separador.
El panel blanco muestra directamente el texto editable, sin mezclarlo con la
referencia. Puedes modificar también el texto amarillo, deshacer sus cambios y
guardarlo con el mismo botón **Guardar**. Mantén sus comillas triples y el número
de bloques; para añadir bloques nuevos utiliza el panel de prescripciones.
Al guardar se conservan las posiciones de los bloques informativos en el
Markdown, incluso si estaban intercalados entre prescripciones.
En PPTP contienen información interna:
clasificación BCCA, unidades de referencia, alcance, avisos de revisión y
trazabilidad. Se conservan en la ficha para consulta, pero **no se
incorporan al PDF ni al ODT**. Solo se exportan las prescripciones situadas fuera
de esos bloques; el título de la ficha se obtiene del catálogo cuando está dentro
del bloque informativo. Las variantes técnicas con condiciones distintas
conservan sus encabezados para no confundir sus prescripciones.

En la biblioteca PPTP, todos los Markdown (documentos generales, índice y fichas)
incluyen un **Registro de cambios** inicial en amarillo, versión 1, con procedencia
«Biblioteca incluida en el software v1.6.0» y fecha 10/11/2026. Esto identifica
la incorporación del registro, no la autoría ni la fecha de las ediciones anteriores.
Las bibliotecas de **Seguridad y Salud**, **RCDs** y **Justificación de precios**
usan el mismo registro por documento, también desde la versión 1. El historial
se guarda en la biblioteca y no se incluye en el PDF ni en el ODT.
En RCDs, **Editar documentación del estudio…** abre ese mismo editor para los
ocho documentos base. Guarda los cambios antes de exportar. Las tablas del
estudio comparten las cabeceras azules, las filas alternas y los bordes suaves
de Seguridad y Salud y Justificación de precios, tanto en PDF como en ODT.
Las cabeceras de tabla conservan Arial Narrow 8 pt en negrita también al vincular
el ODT al maestro ODM, salvo los ajustes explícitos del proyecto.
La **Tabla 1** cierra **1.1. Antecedentes** y deja en blanco los datos generales
sin rellenar. **1.2. Descripción de la actuación** reutiliza la descripción
guardada en Seguridad y Salud o, en su defecto, en el PPTP. El pie toma el número
de anejo de Estructura documental y las citas normativas enlazan con el BOE o
EUR-Lex. El estudio conserva los títulos numerados de las tablas sin añadir
párrafos de «Véase la Tabla…».
En la **Tabla 2**, cada unidad de obra aparece en su propia fila, sin repetir
el código LER ni la descripción del residuo dentro del mismo grupo. Las tablas
4, 5 y 6 se centran y ocupan el 80 % del ancho útil. La tabla de umbrales
indica «Sí» solo cuando el peso estimado de la fracción supera el límite;
no sustituye la comprobación de las obligaciones de separación.
Los títulos de RCDs siguen la jerarquía estándar: 16 pt para el documento,
14 pt para las secciones y 12 pt para las subsecciones de primer nivel.
**Estilos de documentos** permite cambiarlos por separado en cada proyecto.

En los documentos generados, las viñetas y las listas numeradas comparten
tabuladores y sangría francesa. Los pies se escriben en mayúsculas sin perder
la numeración de página. Las tablas integradas en textos narrativos conservan
su título «Tabla X. …» y, cuando corresponde, la referencia «Véase la Tabla X.».
Los listados económicos (mediciones, presupuestos, precios, certificaciones y
desviaciones), incluidos los de Seguridad y Salud y los listados del anejo de
Justificación de precios, no llevan esas referencias ni captions. El detalle de
medición se sitúa bajo la definición de cada unidad de obra. Los elementos de
maquetación (por ejemplo, las columnas de firma) tampoco se numeran.
Las cabeceras comunes de los listados económicos llevan fondo azul claro;
se conservan las cabeceras azul oscuro que ya tienen su formato específico.

En **Justificación de precios**, los títulos de las secciones 3, 4 y 5 heredan
el estilo **TemplateHeading** de la plantilla ODT, no **Heading 1**, y mantienen
la negrita salvo que se desactive en los estilos del proyecto.
La cabecera del listado de precios
elementales y las bandas de capítulo del listado de descompuestos usan fondo
azul y texto blanco en ODT y PDF.

En **Justificación de precios → Editar costes indirectos…**, revisa las filas de
personal, instalaciones provisionales y levantamientos o análisis, separados
por franjas de color. Las tarifas
iniciales son cero: debes introducir las que correspondan a la obra. El coste
del personal se calcula con las unidades, la tarifa mensual, los meses y la
dedicación. Las instalaciones no llevan dedicación; para levantamientos y
análisis se introduce directamente el importe total. Al abrir proyectos
anteriores se conserva el importe imputado de esas filas. El anejo divide el
total entre el coste directo de las partidas,
limita K₁ al 2 % y añade un 1 % por imprevistos. Si el resultado difiere del
porcentaje del presupuesto, se indica la diferencia. Pulsa **Aplicar K al
presupuesto** para guardar el porcentaje calculado en **Configuración** y crear
o actualizar las líneas de indirectos de las partidas sin duplicarlas. Editar
la tabla o exportar el anejo no aplica el porcentaje automáticamente. Las tablas
del texto se citan en el párrafo anterior. La tabla de interés equivalente
se presenta centrada y recoge tipos del 2 %, 4 %, 6 % y 8 %. En los listados de auxiliares y
descompuestos solo se titula la primera tabla de cada sección. Los listados de
precios mantienen su maquetación habitual, con un relleno azul suave en
cabeceras y filas alternas.

Encima del panel amarillo se muestran la versión y el último autor. Antes de guardar
una modificación del texto amarillo o blanco debes introducir **Autor del cambio**
y una fecha válida **DD/MM/AAAA** (se propone el día actual); la descripción es
opcional. Cada guardado con cambios reales añade una entrada al principio del
historial e incrementa automáticamente la versión. No se crea una revisión por
guardar sin cambios o por deshacer toda la edición.
Las entradas anteriores del historial deben conservarse; para registrar un cambio
se utilizan los campos superiores, no se reescriben esas entradas.
Crear o renombrar una ficha PPTP también requiere autor y fecha y queda registrado.
Los datos del autor y la descripción se limpian después de guardar para identificar
la siguiente edición. Si falta algún dato obligatorio o falla el guardado, se mantienen
las ediciones pendientes sin añadir una revisión. El historial nunca se exporta
al PDF ni al ODT. Este control de versiones no se activa en Seguridad y Salud.

Puedes añadir varios bloques informativos a una ficha. Las comillas deben estar
en líneas independientes y quedar emparejadas; un bloque sin cerrar impide
guardar o generar. Si una ficha solo contiene información interna y carece de
prescripciones, la generación avisa: debes completarla o desmarcarla, no se
inserta una ficha vacía.

En el PDF y el ODT, los apartados **Descripción**, **Ejecución**, **Medición**,
**Valoración** y **Medición y valoración** se presentan como líneas en negrita,
sin numeración ni entrada propia en el índice. El título de cada ficha conserva
su numeración. Las listas `1.`, `2.`, `3.` se exportan con un párrafo por elemento
y las expresiones entre `**` conservan la negrita, también dentro de las listas.

Los tabuladores de las fichas se conservan en el ODT como tabulaciones editables,
incluidas las situadas dentro de un texto en negrita. En PDF, los tabuladores
iniciales mantienen la sangría y las filas separadas por tabuladores se alinean
en columnas con ajuste de texto. Las líneas tabuladas no se unen en un párrafo.

El ODT del PPTP hereda los estilos de cuerpo y títulos de la plantilla seleccionada
(por ejemplo, **Cuerpo**, **Text body**, **Título 1** o **Heading 1**) y aplica
la presentación común del informe y la tipografía configurada. Si falta un nivel,
se utiliza el estilo general de encabezado de la plantilla o el estilo del
programa como respaldo. Los separadores y listas siguen siendo editables, sin
alterar el archivo de plantilla original.

Selecciona una carpeta terminal que ya tenga fichas para activar **Nueva ficha...**.
Utiliza nombres como `01RPN-Retirada de peldaños de piedra natural.md`: el código
debe pertenecer a la familia de la carpeta. Tras crearla, escribe sus prescripciones
y pulsa **Guardar**. Para cambiar el nombre, selecciona una ficha y pulsa
**Renombrar ficha...**. Si hay cambios pendientes, puedes guardarlos, descartarlos
o cancelar. La creación y el renombrado actualizan el ZIP de forma atómica; en
PPTP también actualizan el catálogo y el índice. Las rutas anteriores quedan
registradas para recuperar las selecciones de proyectos guardados antes del cambio.

Abre **Redacción → RCDs**. El modelo procede de las
hojas **Resumen**, **Lista MAM** y **Presupuesto** del ODS aportado, pero no
necesita ese archivo para funcionar. Es una estimación revisable, no una
certificación de cantidades reales ni de cumplimiento normativo.

### Paso 1. Datos de cálculo

Completa los campos pendientes (o indica cero si no proceden) y revisa los
valores recuperados. Se muestran las partidas de origen de la superficie y la
excavación, y se advierte del carácter estimado del movimiento de tierras;
no se repiten avisos genéricos junto a tarifas y coeficientes:

- **Superficie afectada**: se usa automáticamente la mayor medición de una
  partida de obra en m², aunque hubiese un valor guardado. No se suman
  superficies que podrían solaparse. Si no hay partidas en m², el campo es manual.
- **Volumen de excavación**: se propone la suma de las mediciones de partidas
  de excavación o desmonte en m³, excluyendo transporte, carga y relleno.
  No se deduce volumen a partir de superficie, toneladas u otras unidades.
- **Presupuesto sin gestión de residuos**: suma del PEM, excluyendo partidas
  o capítulos identificados como gestión de residuos por su descripción.
  Comprueba que no se hayan omitido ni incluido conceptos indebidamente.
- **Movimiento de tierras / trabajos previos**: estimación por las descripciones
  y capítulos; se conserva como dato de referencia, no se usa para la antigua
  fórmula B1 del ODS.
- Coeficiente volumen/superficie (inicial 0,15 m³/m²), densidad global,
  porcentajes de peso y densidades por grupo, precios de gestión y costes
  complementarios: todos revisables.

Los valores particulares de la obra del ODS (superficie, excavación e importes)
no se aplican automáticamente a nuevos proyectos. Los datos deben ser finitos
y no negativos; densidades y presupuesto deben ser mayores que cero. Los
porcentajes individuales admiten de 0 a 100. El porcentaje de tierras no se usa:
ese grupo parte directamente del volumen de excavación.

Pulsa **Aceptar y revisar residuos** para pasar al segundo paso en la misma
ventana. **Datos de cálculo** permite volver al formulario. Los cambios de ese
formulario solo se aplican cuando se aceptan.
Los textos del estudio se editan en **Editar documentación del estudio…**,
no en el formulario de cálculo.

### Copiar las demoliciones al transporte a vertedero

En el primer paso, pulsa **Llevar mediciones de demolición a transporte a
vertedero**. Se abre una tabla de revisión con cada línea de medición, su
partida de origen, cantidad, material/LER y factor de conversión:

- Se proponen partidas de demolición, retirada, levantamiento y desmontaje
  por su descripción o capítulo. Desmarca las que no procedan.
- Las partidas originales no se mueven ni se borran. Se copia el parcial de
  cada línea, conservando código, descripción y comentario de origen. Se
  omiten las líneas de subtotal; una partida sin desglose aporta su medición.
- En **m³**, el factor es 1. Para **m²**, introduce el espesor en metros; para
  **m**, la sección en m²; para **ud**, el volumen por unidad; para **t**, los
  m³ por tonelada. No se suponen espesores, densidades de conversión ni
  esponjamiento. No se permite copiar una línea incluida sin material y factor.
- Confirma el material y su código LER. Las coincidencias ambiguas se dejan
  pendientes. Los descuentos se conservan, pero el volumen neto por residuo
  no puede ser negativo.
- Elige la partida de transporte. Si hay varias, debes seleccionar una; el
  destino debe estar medido en m³. También puedes crear una partida nueva.
- Se mantienen las líneas manuales y los precios, rendimientos y descompuestos
  existentes. El botón **+** queda desactivado mientras el presupuesto conserve
  líneas identificadas con `[RCD demolición]`.

La partida automática tiene código único, unidad m³ y **precio inicial cero**.
Su descripción y un aviso recuerdan que debes **revisar costes, rendimiento,
descomposición, distancia, esponjamiento y condiciones de transporte y vertido**.
El cero no es un precio válido de presupuesto.

Al copiar se activan los **volúmenes revisados por material**, en sustitución
del reparto por superficie y porcentajes del ODS. La superficie, el coeficiente
de generación y la densidad global dejan de intervenir; las densidades de grupo
siguen sirviendo para calcular el peso. Se conserva el volumen de excavación,
salvo que se hayan revisado también mediciones del grupo tierras, que lo
sustituyen. Los campos del modelo que ya no intervienen pueden quedar vacíos.
Revisa el presupuesto sin gestión de residuos después de modificar el
transporte: no se sobrescribe un presupuesto introducido manualmente.

Las mediciones copiadas, sus conversiones y materiales se guardan con el
proyecto y aparecen en los informes PDF/ODT. Las marcas X del segundo paso
permiten excluir residuos del cálculo, pero no borran las líneas del transporte.
Para volver a importar las demoliciones, retira primero las líneas traspasadas
del presupuesto.
Cancelar la tabla de revisión no modifica el presupuesto.

### Paso 2. Revisar residuos y guardar

La lista de residuos tiene cabecera verde azulada y la vista económica,
cabecera azul. Ambas alternan el fondo de las filas para facilitar la lectura.

La tabla muestra las 57 filas del modelo con **X**, grupo, código LER, descripción
y la partida que motivó la detección:

- Se reconocen códigos LER explícitos o materiales mencionados en partidas de
  demolición, retirada, excavación, fresado, etc. Los suministros, por sí solos,
  no se consideran residuos.
- Una coincidencia de texto es orientativa y no una clasificación acreditada.
  Los residuos no reconocidos aparecen sin X.
- Pulsa la primera columna, **X** o **Espacio** sobre la fila seleccionada para
  incluir o excluir manualmente. Las evidencias se mantienen aunque cambies
  la marca y las selecciones manuales no se vuelven a detectar al reabrir.
- Revisa los peligrosos y los códigos LER antes de emitir el informe. El ODS
  repite ciertos códigos y sitúa aislamientos no peligrosos en el grupo
  «potencialmente peligrosos y otros»; se conservan sus filas diferenciadas,
  sin presentar esa agrupación como una clasificación legal actualizada.
- La vista inferior recalcula el presupuesto al cambiar las marcas.

**Guardar RCDs en el proyecto** sincroniza el capítulo de residuos y guarda los
datos, coeficientes, precios, selecciones y evidencias en el proyecto. Cerrar
conserva las ediciones aceptadas en memoria; guarda el proyecto para persistirlas.

### Previsiones de gestión y destinos

En la segunda pestaña del paso de revisión, selecciona las previsiones de
**segregación**, **reutilización** y **valorización en la obra**. Puedes marcar
varias; **No se prevé…** es excluyente con las operaciones concretas del mismo
grupo. Indica el destino inicial de cada reutilización y concreta las opciones
**Otros** y la justificación de la fracción mezclada cuando las selecciones.

La tabla de destinos reúne una fila por **LER seleccionado**, con residuo,
tipo y nivel del modelo. Elige el destino habitual en el desplegable e identifica
el gestor o instalación previstos; **Otro destino** requiere una descripción.
No se asigna vertedero automáticamente. Revisa la clasificación legal y la
habilitación del gestor: las opciones no constituyen una autorización.
Desmarcar y volver a marcar un residuo conserva su destino.

Las decisiones se guardan en el JSON y aparecen en el PDF y el ODT, conservando
como observaciones los textos particulares anteriores. Se permite exportar sin
completarlas: los datos que falten mantienen avisos **PENDIENTE** específicos.

### Medidas preventivas

La tercera pestaña organiza las medidas en cuatro bloques: **diseño y proyecto**,
**suministro, acopio y manipulación**, **ejecución y demolición**, y **residuos
peligrosos y formación**. Las medidas generales vienen marcadas inicialmente.
Las específicas —industrialización, equilibrio de tierras, materiales reciclados,
demolición selectiva y reutilización directa— se activan solo si proceden.
Todas las casillas son revisables; desmarcarlas no exime de obligaciones legales.

Solo las medidas seleccionadas se incorporan al apartado **1.9**, agrupadas
en subapartados y redactadas como previsiones, no como actuaciones ya acreditadas.
Se cita el artículo **4.1.a), apartado 2.º, del RD 105/2008** y la jerarquía de
la **Ley 7/2022**. El **Decreto 73/2012** se menciona para la parte de la obra
situada en Andalucía según los municipios configurados, no para otras ubicaciones.
Las selecciones, incluidas las desmarcadas, se conservan al guardar y reabrir
el proyecto; no se vuelven a marcar automáticamente. Si no seleccionas ninguna
ni hay texto particular, permanece el aviso de prevención pendiente.

### Centros de gestión

La cuarta pestaña permite mantener un **catálogo local de instalaciones** y
marcar las previstas para el proyecto. El catálogo comienza vacío: no es una
base oficial ni acredita que una instalación esté autorizada. Puedes consultar
SIRA desde **Consulta → Instalaciones gestoras/productoras de residuos**.

**Añadir centro…** abre una ficha con **Instalación**, **Titular**, **Dirección**,
**Provincia / Acceso**, **Código NIMA** y **Autorización / Operación**. Al guardar,
el centro se añade al catálogo y queda marcado para el proyecto. **Editar centro…**
permite modificar todos esos datos. El nombre es obligatorio; el NIMA, si se
introduce, debe tener diez dígitos y conserva sus ceros iniciales. Los demás
datos desconocidos pueden quedar pendientes, sin inventar autorizaciones.

El filtro busca en todos los campos, sin distinguir acentos ni mayúsculas;
admite varias palabras. **Solo centros del proyecto** limita la vista a los
marcados. Filtrar no cambia las selecciones. Desmarcar retira el centro del
informe, pero no lo borra del catálogo. Se detectan duplicados por NIMA o por
identificación y emplazamiento, y se avisa si otra ventana cambió la ficha
antes de guardarla. **Actualizar catálogo** recupera los cambios disponibles.

El catálogo se guarda en `rcd_centros_gestion.sqlite3`, dentro de los datos de
usuario de la aplicación, y se reutiliza en otros proyectos. El JSON del proyecto
conserva una copia de los centros marcados: al moverlo a otro equipo no depende
del catálogo original. Editar un centro marcado actualiza el catálogo y el
proyecto actual, sin reescribir los proyectos anteriores. Las copias procedentes
de otro equipo pueden incorporarse al catálogo local editándolas y guardándolas.

En **PDF y ODT**, los centros seleccionados aparecen en el apartado **1.8**,
después de los destinos por LER, en una tabla con caption previo,
**Centros de gestión de residuos previstos**, y el estilo azul estándar.
Los campos sin completar mantienen avisos **PENDIENTE**. La selección de un
centro no sustituye la comprobación de los residuos y operaciones autorizados.

### Incorporar la gestión de residuos al presupuesto

El icono **+** indica que una herramienta incorpora datos al presupuesto
(RCDs, Seguridad y Salud o mediciones BIM), no que guarda un archivo.
La acción se desactiva si los datos ya están incorporados; en BIM, sigue
disponible si quedan mediciones nuevas válidas. **Aplicar K al presupuesto**
se vuelve a habilitar cuando hay un valor nuevo que aplicar.

Al pulsar **Guardar RCDs en el proyecto**, se crea un capítulo nuevo
**Gestión de residuos** en el presupuesto y se guarda junto al proyecto:

- **Nivel I**: tierras y pétreos de excavación.
- **Nivel II**: naturaleza pétrea, no pétrea y potencialmente peligrosos/otros.
- **Otros costes**: complementos B1 y B2 y gestión B3.

Las cuatro tipologías se incorporan como partidas en **m³**, con su volumen y
precio de gestión. Los complementos se incorporan como **1 ud**, con su importe
calculado como precio. Se mantienen las siete filas, incluso las de importe
cero, sin añadir otra partida de total que duplicaría el coste.

Los importes de estas partidas se redondean individualmente a céntimos: sin
costes indirectos, el total del capítulo coincide con la estimación de la herramienta. Si hay
**costes indirectos** configurados, se aplican además, con el mismo criterio
que en las demás partidas. El apartado **1.11** del informe cita el total real
del capítulo, incluidos sus costes indirectos.
Las demás partidas mantienen su comportamiento de cálculo anterior.

Al volver a guardar se actualizan las mediciones y precios de las partidas
generadas, sin crear otro capítulo ni duplicarlas. También se conserva su
planificación y certificaciones. Una vez incorporado el capítulo, el guardado
normal del proyecto actualiza sus partidas con el último estado RCDs aceptado.
Las partidas manuales y el transporte existente no se sustituyen ni se borran:
revisa que no estén presupuestando ya los mismos costes de gestión.

Los códigos de capítulo y partidas se eligen sin sobrescribir códigos existentes.
Para cambiar mediciones o precios generados, edita los datos en RCDs: el próximo
guardado reemplaza las ediciones directas de esos campos. Si cancelas el
guardado o falla la escritura, el capítulo queda en memoria como cambio pendiente;
todavía debes guardar el proyecto para conservarlo en disco.

### Informe y cálculo revisado

**Generar informe RCDs** utiliza **PDF u ODT** y la **plantilla de cabecera y pie**
elegidos en el diálogo de guardado y en **Archivo → Configuración**, respectivamente.
Incluye los datos de cálculo y los residuos seleccionados con su procedencia.
El apartado **1.11. Presupuesto de gestión de RCDs**, al final de la memoria,
cita el código actual del capítulo del presupuesto y su importe en letra,
seguido de la cifra entre paréntesis. Se toma el total real del capítulo,
incluidas sus partidas manuales y costes indirectos, sin añadir GG, BI ni IVA;
no se sustituye por la estimación de la herramienta. Si falta el capítulo o
hay varios capítulos generados sin una referencia única, se dejan marcadores
**PENDIENTE**. Las bibliotecas anteriores se adaptan al exportar sin sobrescribirlas.
Se elimina la sección independiente **3. Presupuesto de gestión de RCDs** y sus
tablas; el cálculo económico detallado sigue disponible en la herramienta.
La tabla **Residuos seleccionados** se ordena por **Código LER**, manteniendo
juntas sus procedencias. Las partidas generadas por el propio estudio no se
utilizan para detectar residuos ni como procedencias o vínculos LER, con
independencia del número de capítulo que tengan asignado. Los textos
explicativos de revisión del modelo se mantienen en la herramienta, pero no
se incluyen en el informe.

- **A1**: volumen de tierras seleccionado × precio de gestión Nivel I.
- **A2**: costes de los grupos pétreo, no pétreo y peligrosos/otros.
  Cuando se han copiado demoliciones, se usan sus volúmenes revisados por
  material y por residuo marcado. En caso contrario se aplica el modelo:
  Peso estimado = superficie × coeficiente volumen/superficie × densidad
  global × porcentaje de peso del grupo. Volumen = peso / densidad del grupo.
  Un grupo participa si tiene al menos un residuo marcado: marcar varias filas
  del mismo grupo no multiplica su volumen ni reparte toneladas por código LER.
- **B1**: complemento Nivel I manual en euros; no se utiliza la fórmula
  incoherente del ODS basada en el umbral 86.000 €.
- **B2**: complemento necesario para alcanzar el mínimo configurado de Nivel II
  (inicial 0,4 % del presupuesto). Si A2 ya lo cubre, es cero.
- **B3**: porcentaje del presupuesto para costes de gestión, alquileres, etc.
- **Total**: suma de A1, A2, B1, B2 y B3. No incluye fianza ni IVA.

Se conservan los porcentajes de grupo del modelo, sin renormalizarlos cuando
se desmarcan residuos; no son porcentajes medidos de la obra. El texto del ODS
mencionaba 0,2 % para Nivel II, mientras su fórmula usaba 0,4 %; aquí el mínimo
es explícito y configurable, no una afirmación de exigencia normativa.

Volúmenes y precios se redondean a dos decimales antes de calcular los costes;
B2 se calcula sobre importes redondeados y el total suma las filas visibles.
Con los datos de ejemplo esto da 13.044,62 €, un céntimo menos que el ODS
original por su distinto redondeo de B2.

## 8 bis. Preparar el PPTP

Abre **Redacción → PPTP**, justo debajo de **Planificación**.
Necesita un presupuesto y `tools/redaccion/pptp/BIBLIOTECA.zip`, que contiene las nueve
secciones generales en su raíz. No necesitas descomprimir las fichas ni conservar
una carpeta `archivos`: el asistente detecta el ZIP automáticamente al abrirse.
Busca las fichas mediante `catalogo.json` y lee únicamente las seleccionadas
al generar. `INDICE_FICHAS.md` está dentro
del ZIP para consultar el inventario cómodamente y no se incluye en el pliego.
Si actualizas la biblioteca, cierra y vuelve a abrir PPTP para cargarla de nuevo.
No incorpora partidas de RCDs ni de Seguridad y Salud.

La biblioteca se organiza hasta la tercera letra BCCA: `01RP_PELDAÑOS` es la
carpeta y `01RPA-…md`, `01RPC-…md`, `01RPN-…md`, etc. son fichas dentro de ella,
no subcarpetas. Las 1.621 fichas específicas proceden de la clasificación y las
descripciones del BC3 BCCA 2023 V02. Incorporan las prescripciones de las 649
fichas comunes sustituidas, que ya no aparecen como archivos separados.
Se conservan únicamente las 35 comunes sin descendientes específicos, para no
perder sus condiciones: la biblioteca contiene 1.656 fichas.
Los nombres distribuidos conservan el código BCCA y se limitan a 60 caracteres
por archivo y 175 por ruta interna del ZIP. Los títulos del pliego eliminan las
repeticiones entre familia y variante sin truncar las prescripciones. Se conservan
los identificadores y los alias de las rutas anteriores, por lo que las selecciones
guardadas siguen funcionando. Para extraer la biblioteca, utiliza una carpeta
de destino corta: su ruta también cuenta para los límites de Windows.
Las condiciones heredadas de variantes distintas se identifican como alternativas
no acumulables y requieren revisión de compatibilidad con la partida concreta.
Las selecciones de comunes retiradas en proyectos anteriores se trasladan a las
específicas correspondientes al código de la partida, conservando las marcas.
Si el código no distingue la variante, las alternativas se mantienen para revisión
manual, sin escoger un material arbitrariamente.
Cada ficha específica delimita su material u operación y distingue las partidas
de referencia como alternativas, no como prestaciones acumulables. Si el BC3
solo define una clasificación sin partidas desarrolladas, la ficha avisa
expresamente de que hay que completar sus prescripciones. Ninguna ficha sustituye
la revisión técnica de sus condiciones antes de incorporarlas al contrato.

1. **Datos del proyecto.** Revisa el título, la entidad y el plazo de garantía
   (incluye la unidad, por ejemplo, «12 meses»). Se toman del proyecto y de
   **Archivo → Configuración**. Puedes corregirlos sin salir del asistente.
   Escribe el resumen de las obras que sustituirá `{{bullet_capitulos_obra}}`.
   El plazo de ejecución se obtiene de la planificación guardada: se expresa
   en días naturales entre el inicio y el fin, considerando su calendario.
   Si no has realizado la planificación, aparece «Pendiente de planificación»
   y un aviso para realizarla. Debes sustituir ese marcador por un plazo manual
   antes de continuar; no se inventa una duración.
   La casilla **Aplicar revisión de precios** está desmarcada por defecto.
   Si la marcas, debes rellenar la **Fórmula de revisión de precios**
   (`{{FORMULA_REVISION_PRECIOS}}`) y la **Justificación**
   (`{{JUSTIFICACION_APLICACION}}`); ambas aparecen en el PPTP. Si no la marcas, es obligatoria la
   **Justificación** de no aplicación (`{{JUSTIFICACION_NO_APLICACION}}`).
   Bajo la casilla se muestra un único campo **Justificación** y, debajo, la fórmula.
   El campo muestra el motivo de la alternativa elegida y conserva por separado
   los textos escritos para aplicación y no aplicación al cambiar la casilla.
   Solo se habilita y exige el campo de la opción elegida; cambiar de opción
   no borra lo escrito. La casilla y ambos textos se guardan en el proyecto.
   Si el plazo no supera dos años (incluidos exactamente 2 años o 24 meses),
   la propuesta inicial permanece desmarcada y se añade automáticamente la justificación
   «no superar el plazo de ejecución previsto los dos años», conservando los
   motivos manuales. La casilla siempre está disponible: puedes marcarla también
   para plazos cortos con fórmula y justificación. La decisión manual se conserva
   al cambiar el plazo, navegar, guardar y reabrir el proyecto.
   Al ampliar el plazo se retira solo ese motivo automático:
   la revisión no se activa por sí sola.
   Para días naturales se cuentan dos años de calendario desde el inicio guardado
   de la planificación (730 o 731 días; un inicio el 29 de febrero tiene aniversario
   el 28 de febrero). Sin fecha de inicio o con un plazo que no se pueda interpretar,
   no se presume una equivalencia: debes revisar y completar la justificación manualmente.
   Los proyectos antiguos se abren sin revisión marcada y requieren completar
   la justificación antes de generar. La aplicación no determina la procedencia
   por importe ni escoge una fórmula: corresponde revisarlos conforme
   al contrato y a la normativa aplicable.
   En los Markdown, `{{#if APLICA_REVISION_PRECIOS}}`, `{{else}}` y `{{/if}}`
   seleccionan una sola alternativa antes de sustituir variables. No se evalúa
   código ni expresiones; los bloques mal cerrados y las condiciones desconocidas
   producen un error explícito. Los bloques amarillos siguen excluidos.
2. **Correspondencias automáticas.** Para una partida `01RPN…`, se propone
   la ficha específica `01RPN` con las prescripciones generales ya integradas, no las de
   piedra artificial, cerámica o madera. Se usa el código de cada ficha, no
   únicamente el de la carpeta. También se incluyen las fichas comunes existentes
   en los niveles antecesores, sin añadir los de sus
   ramas hermanas. Cada fila muestra la partida, el código y título de la ficha
   y su check, inicialmente marcado. Puedes desmarcarlo con el ratón o con Espacio.
   Al seleccionar una fila puedes leer su ruta y advertencias.
   Si la partida no identifica una ficha pero su subcapítulo tiene un código
   UNI explícito, por ejemplo `01T#`, se proponen las fichas de esa clasificación
   y sus descendientes para revisión. No se interpreta un capítulo ordinal
   como `01#` como clasificación de todas sus partidas.
3. **Partidas sin coincidencia y normativa.** Haz doble clic en la segunda
   columna (o pulsa Intro) para elegir una ficha del índice. Puedes añadir
   más fichas a la misma partida o desmarcar las que no deban incorporarse.
   No se puede generar con una partida marcada pero sin ficha.
   En la pestaña **Disposiciones técnicas legales**, revisa las referencias
   correspondientes a los códigos elegidos y sus condiciones. Las candidatas
   se proponen marcadas; las referencias con estado `revision`, desmarcadas.
   No aceptes una referencia sin comprobar ámbito, vigencia y régimen aplicable.

**Aceptar y generar** solicita el destino del documento y guarda primero
la revisión en el JSON del proyecto (pide su ubicación si aún no existe).
El formato PDF u ODT se elige en el diálogo de guardado; la plantilla de cabecera
y pie procede de la configuración general. Se ensamblan todos los documentos Markdown numerados de la
raíz del ZIP en orden de nombre, sustituyendo las variables. La biblioteca actual
contiene las secciones `01` a `09`; las fichas elegidas se incorporan después del
último documento general, bajo el apartado 9 de materiales, ejecución, medición
y abono. Las bibliotecas antiguas con cuatro secciones siguen siendo compatibles.
Los archivos sin prefijo numérico no se incorporan al pliego.
La numeración de los documentos generales debe ser consecutiva, sin secciones
intermedias ausentes; si falta alguna, se avisa antes de generar.
La normativa se detecta por sus marcas `NORMATIVA_UNI`, no por el número de
sección: ahora está en la `07`. Solo se incluyen las referencias seleccionadas,
en su posición original, conservando el resto del texto general de ese apartado.
Una ficha común a varias partidas aparece una vez.

El documento comienza con un índice de contenidos. Su profundidad se
limita con **Niveles del índice (1–6)** en el primer
paso del asistente: por defecto se muestran dos niveles. La opción se guarda
con el proyecto, se aplica a PDF y ODT y no elimina subtítulos del cuerpo.
Los párrafos se muestran justificados. Las secciones continúan sin saltos de
página forzados: se permite dividir los párrafos entre páginas, manteniendo
los títulos junto al inicio del texto. El índice inicial sí se separa del cuerpo.
Todos los títulos y subtítulos aparecen en mayúsculas, con numeración jerárquica también para los
niveles `###` y `####` de las fichas. El capítulo 9 se divide primero por los
capítulos de dos dígitos de la base de precios de la Junta (`01`, `02`, …),
mostrando solo su nombre, sin el prefijo «CAPÍTULO 01», «CAPÍTULO 02», etc.
Se conserva la numeración jerárquica del documento. Solo aparecen grupos con fichas seleccionadas.
Dentro de cada grupo se incorporan las fichas completas ordenadas por código UNI,
con sus apartados de definición o descripción, ejecución, medición y abono.
No se añaden agrupaciones intermedias por letras ni se cambian la selección
guardada o los documentos originales. Por ejemplo: `9.1 DEMOLICIONES Y TRABAJOS PREVIOS`,
`9.1.1 ARCOS Y BÓVEDAS …`, `9.1.1.1 DEFINICIÓN`. Con dos niveles de índice
se ven los grupos; con tres también las fichas, y con cuatro sus apartados.
En PDF, el índice enlaza a las páginas calculadas
al generar. En ODT es un índice nativo: actualízalo desde Writer si cambia la
paginación (botón derecho sobre el índice → **Actualizar índice**).

La cabecera conserva los elementos de la plantilla, sin añadir los títulos del
proyecto ni del pliego en cada página. En el pie, coloca `{{capítulo}}` o `{{capitulo}}` donde
deba aparecer «PLIEGO DE PRESCRIPCIONES TÉCNICAS PARTICULARES» y `{no_pagina}`
donde deba aparecer el número de página. También se admite `{{no_pagina}}`.
En ODT, el número es un campo automático que se actualiza al paginar el documento.
Los marcadores pueden estar en párrafos o en celdas de una tabla del pie.
Solo se rellenan los marcadores que existan en la plantilla: si falta el del
título o el de la página, no se añade ese elemento por separado.

Al reabrir el proyecto se conservan las asignaciones, los checks y el resumen;
el plazo se actualiza desde la planificación si está disponible. Cancelar
antes de generar no aplica la revisión. Si el presupuesto cambia mientras
el asistente está abierto, ciérralo y vuelve a abrirlo para revisar las partidas.
El pliego generado requiere revisión por el técnico responsable; la selección
por códigos no acredita cumplimiento normativo ni corrige las advertencias
de los textos de origen.

## 9. Planificar la obra

Abre **Redacción → Planificación**.

En **Parámetros**, revisa la fecha de inicio, horas por jornada, escala, modalidad
del plan y festivos. Los festivos iniciales son orientativos: comprueba los del
municipio y los del periodo real de la obra.

Para programar **por fases**, pulsa **Configurar fases de obra…** en
**Parámetros** y añade las fases en orden. Un desfase de 0 inicia la fase
después de la anterior, uno positivo deja días laborables de pausa y uno
negativo permite el solape. No puede adelantarse al inicio de la fase anterior.
Las fases vacías no añaden plazo.

En **Secuencia y plan de trabajo**:

- Define equipos o una duración manual cuando sea necesario.
- Configura la predecesora, relación y desfase de cada actividad.
- **FC**: fin-comienzo; **CC**: comienzo-comienzo; **FF**: fin-fin;
  **CF**: comienzo-fin.
- Marca las actividades que deban abarcar toda la obra.
- El encadenado automático enlaza las actividades en secuencia.
- Usa **Guardar planificación en plantilla** para exportar el informe en ODT
  editable o PDF en A3 horizontal.
- Pulsa **Ver detalle completo** para generar la vista gráfica y guardarla como
  PNG o PDF; esta salida es independiente del informe A3.

En la columna **Reparto por fases**, asigna a cada partida porcentajes que sumen
100 %. Si no indicas reparto, se ejecuta en la primera fase. Las actividades de
**Toda la obra** no se reparten. La duración se calcula para la medición de cada
tramo; si has fijado una duración manual, se reparte en días enteros con al
menos un día por tramo. Las relaciones entre actividades se aplican dentro de
cada fase, y dos tramos de la misma partida nunca se solapan. El Gantt detallado
muestra un tramo por fase, y Certificaciones no imputa avance en las pausas.

Revisa que la secuencia sea coherente y no tenga dependencias circulares.
El botón **Guardar** guarda la planificación mediante el proyecto.

## 10. Registrar certificaciones

Abre **Seguimiento → Certificaciones**. La tabla muestra hasta 24 meses del
plan económico, con columnas de previsión y certificación. Si importas una
certificación BC3 fuera de ese intervalo, la tabla se amplía para incluirla.

Un BC3 que declara una certificación se abre en la ventana principal en
**solo lectura**: sus mediciones son certificadas, no el presupuesto original.
No se crea un proyecto ni se modifica el archivo. Para incorporarlo a una obra,
abre primero el presupuesto original y, en Certificaciones, pulsa
**Importar certificación BC3…**.

Los BC3 de certificación FIEBDC contienen mediciones **acumuladas a origen**.
La importación utiliza el mes y número de su cabecera y obtiene el importe
mensual restando el acumulado anterior. Importa las certificaciones desde la
número 1 y en orden de fecha, en meses distintos. Para evitar asignaciones
incorrectas, deben coincidir capítulo, subcapítulo, código, unidad y precio;
se rechazan partidas ambiguas, certificaciones anteriores modificadas o
manuales, disminuciones del acumulado y números anteriores ausentes. Si
aparece alguna de estas situaciones, revísala y registra el importe manualmente.
La importación no altera las mediciones del presupuesto y los cambios deben
guardarse en el proyecto.

1. Para usar una previsión como punto de partida, pulsa su cabecera **Plan** y
   después **Copiar plan seleccionado a su certificación**.
2. Haz doble clic en una celda de certificación para introducir el importe del mes.
3. Confirma la edición con **Enter**.
4. Consulta la desviación respecto al plan y escribe su justificación.
5. Guarda con el botón **Guardar**.

Las diferencias se redistribuyen sobre la previsión futura disponible. Si no
hay saldo suficiente para compensar un exceso, revisa la advertencia y justifícalo.
Comprueba siempre la planificación resultante.

### Informes de certificación

Pulsa primero la cabecera **Certificación** del mes que quieres documentar.
Después abre **Informes** en esa misma ventana:

- **Resumen certificaciones**: importes por capítulo, GG, BI, baja, IVA y líquido.
- **Certificaciones con mediciones**: partidas del mes y cantidad calculada como
  importe certificado dividido por precio unitario.

Ambos incluyen únicamente las partidas con importe certificado distinto de cero
en el mes seleccionado. No son certificaciones acumuladas.
El porcentaje del resumen se refiere al presupuesto de cada capítulo.

El detalle **no inventa líneas ni dimensiones de medición** ni copia las del
presupuesto como si se hubieran ejecutado ese mes. Muestra la cantidad derivada
con seis decimales; el importe mensual guardado prevalece. Un precio unitario
cero impide calcular esa cantidad.

**Informe de desviaciones** permite elegir PDF u ODT al guardar, con la misma
cabecera, pie y estilos del resto.
Incluye todas las partidas del mes seleccionado, también las pendientes de
certificar: capítulo, código, resumen, previsión original, certificado,
desviación (certificado menos previsión) y justificación, con sus totales.
Para partidas ya certificadas usa la previsión original guardada antes del
ajuste del plan, como los indicadores de desviación de la tabla.

## 11. Controlar la facturación

Abre **Seguimiento → Facturación** para acceder directamente a la tabla.
Pulsa **Carpeta…** para elegir la carpeta de facturas PDF. La selección inicia
su lectura; **Actualizar lectura** vuelve a leer todos sus PDF cuando lo necesites.
La carpeta se conserva dentro del proyecto; también puedes
cambiarla desde **Carpeta…** en la tabla. Se leen todos los PDF de esa carpeta
(no las subcarpetas), de forma local y sin enviarlos a servicios externos.

La aplicación busca las palabras **Obra**, **Expediente**, **Fecha**, **Partida**
e **Importe** y tablas con cabeceras **Partida / Importe**. También admite tablas
sin bordes con columnas separadas por espacios. Los documentos escaneados,
cifrados, dañados o con formatos no reconocidos se señalan para revisión:
no se inventan importes ni se realiza OCR automáticamente. Cada PDF nuevo
tiene su columna, aunque no se haya podido interpretar.

### Costes y asignación de facturas

- **Unificar recursos** muestra una sola fila por recurso con el mismo código,
  descripción, tipo y unidad, sumando sus importes entre todas las partidas.
  Los precios distintos también se acumulan si corresponden al mismo recurso;
  los costes sin código de recurso permanecen separados.
  Oculta **Capítulo** y **Partida** y muestra **Solo lectura**: no se pueden
  editar importes en la tabla agrupada. La columna de la factura seleccionada,
  el previsto, el facturado global o acumulado y la diferencia se suman por grupo.
  Se mantienen los filtros y el periodo elegido. Desactiva el botón para volver
  al detalle editable; no se modifican las filas ni las asignaciones guardadas.
- Cada fila representa un recurso dentro de una partida: material, mano de obra
  o maquinaria. Los auxiliares se desglosan hasta sus recursos. Los porcentajes
  no se consideran recursos facturables.
- Los botones **▧**, **⚙** y **RCDs** filtran materiales, maquinaria y gestión de
  residuos, respectivamente. Solo uno puede estar activo; pulsa otra vez para
  mostrar todas las filas, incluida la mano de obra y los costes de tipo Otro.
  Los filtros no modifican importes ni asignaciones.
- Las partidas de gestión y transporte generadas desde RCDs aparecen como
  **RCDs**, por su coste directo total, sin duplicar sus componentes.
- El coste previsto inicial es **medición de partida × rendimiento de recurso
  × precio del recurso**, incluidos los precios editados del proyecto.
- Si una partida no tiene desglose o faltan recursos, se crea una fila editable
  de tipo **Otro** por su coste directo. Los recursos ausentes se notifican.
- Solo se asignan automáticamente códigos de recurso exactos y únicos,
  o combinaciones exactas **partida / recurso**. Revisa estas asignaciones.
  Los códigos presentes en varias partidas y los textos ambiguos quedan pendientes.
- Selecciona la factura y pulsa **Revisar líneas** para ver las incidencias y
  asignar cada línea a la fila adecuada. Puedes añadir, editar, eliminar
  o desasignar líneas. Para repartir un importe entre varios recursos, introduce
  los importes repartidos directamente en sus celdas y revisa la diferencia.
- Selecciona una factura en el desplegable o en el listado superior. La tabla
  muestra solo su columna, identificada por la **fecha de la factura**. El
  desplegable conserva fecha y nombre para distinguir facturas del mismo día.
- Haz doble clic en el importe de esa columna, sobre la fila del material,
  maquinaria o RCD correspondiente, para asignarlo o modificarlo directamente.
  **Enter** o salir de la celda confirma; **Esc** cancela. Solo se modifican los
  importes de la factura seleccionada; los datos del coste y el previsto no
  son editables. Un cero retira el importe y se admiten abonos negativos.
- Si sustituyes manualmente el importe de una fila con líneas PDF asignadas,
  esas líneas quedan pendientes: el nuevo importe se conserva como asignación
  manual. Esto evita que una reasignación posterior descuente importes antiguos.
- **Sin asignar/diferencia** compara el importe leído/declarado con el total
  introducido en la columna. Los importes sin asignar no se suman como facturados.
  El importe leído/declarado inicial es la suma de las líneas reconocidas,
  no una identificación automática del total fiscal de la factura.

### Edición y guardado

Las facturas se ordenan de la más antigua a la más reciente, tanto en el listado
como en las columnas de costes. Se admiten fechas `dd/mm/aaaa`, `dd-mm-aaaa`,
`dd.mm.aaaa`, `aaaa-mm-dd` y `aaaa/mm/dd`; las fechas vacías o no reconocidas
quedan al final. Las fechas y demás datos de cabecera se obtienen del PDF,
no se añaden ni editan facturas manualmente.

La ventana se divide verticalmente al 50 %: facturación a la izquierda y
visor PDF integrado a la derecha. Arrastra la separación para reajustarlos.
El listado superior muestra solo **Fecha** y **Nombre del fichero (clic para abrir)**,
sin repetir el nombre de la factura, también para los PDF cuya lectura haya fallado.
Al seleccionar una factura en el listado o desplegable, su PDF se muestra a la
derecha sin abrir otra ventana. Puedes cambiar de página con **← / →**, ajustar
el zoom y desplazarte con las barras o la rueda. El zoom del 100 % ajusta la página
al ancho del panel. **Abrir PDF externo** conserva la opción del visor predeterminado.
Los documentos escaneados también pueden visualizarse aunque no se extraigan
sus datos. Los errores de apertura aparecen en el panel sin impedir la facturación.

Si has movido el archivo, selecciona su nueva
carpeta y actualiza la lectura: se recupera la ruta de un PDF idéntico cuyo
archivo original ya no exista, conservando sus asignaciones.

No hay botones para añadir, editar o eliminar costes: las filas proceden del
presupuesto. Las filas personalizadas de proyectos anteriores se conservan.
**Eliminar factura** retira sus asignaciones del proyecto, pero no borra el PDF;
si sigue en la carpeta, la siguiente lectura volverá a incorporarlo.

Las columnas **Previsto**, **Facturado** y **Restante** permanecen fijas en el
lateral derecho, incluso al desplazar las facturas horizontalmente.
**Restante = Previsto − Facturado**; los excesos se muestran en rojo.

En **Periodo acumulado**, **Todo el proyecto** compara el coste previsto total
de cada fila con todas sus facturas asignadas. Al elegir un mes `aaaa-mm`,
**Acumulado** suma solo facturas con fecha válida hasta el último día de ese
mes, incluidas las de años anteriores y los abonos; la **Diferencia** es el
previsto total del proyecto menos ese acumulado. No se distribuye el previsto
por meses. Este selector afecta a los totales de la derecha, no a la factura
que estás editando: la tabla mantiene exclusivamente la factura seleccionada,
aunque su fecha quede fuera del periodo de comparación.

Las facturas sin fecha o con fecha no reconocida se incluyen en el total global,
pero no en ningún acumulado mensual; se indica cuántas quedan excluidas.
**Sin fecha válida** permite revisar exclusivamente esos importes. Corrige su
fecha en el documento de origen y actualiza la lectura para que se incorporen
al mes correspondiente.
El pie resume solo las filas del filtro activo y el periodo elegido. Cambiar
filtros o periodo no altera los datos guardados.

**Actualizar lectura** relee todos los PDF, incorpora documentos nuevos sin
duplicar archivos con el mismo contenido y actualiza las cabeceras, fechas,
líneas e importes leídos de los ya importados. Conserva sus identificadores
y los importes asignados a cada recurso. Las líneas que no hayan cambiado
conservan también su asociación. Si desaparecen o cambian líneas asignadas,
sus importes permanecen como asignaciones manuales y se avisa para revisar
la diferencia. Si falla la relectura, se notificará y conservará la factura anterior.
Los documentos retirados de la carpeta no se eliminan de la tabla automáticamente.

Pulsa **Guardar** para conservar carpeta, filas, facturas, asignaciones y
ediciones dentro del proyecto. El botón aparece con fondo negro mientras hay
cambios pendientes y recupera su color al guardar.
Si aún no se ha guardado el proyecto, se solicita su ruta. Espera a que termine
la lectura de PDF antes de guardar. Cerrar la ventana conserva los cambios
en memoria, pero debes guardar el proyecto para persistirlos. Las filas son una
instantánea editable del presupuesto al iniciar la facturación: los cambios
posteriores del presupuesto no sustituyen los costes personalizados.
Los importes deben usar un criterio homogéneo (por ejemplo, todos sin IVA);
no se deducen ni se añaden impuestos automáticamente.

## 12. Resolver problemas frecuentes

| Problema | Comprobación |
| --- | --- |
| No se abre el programa | Ejecuta desde PowerShell y revisa el mensaje; instala las dependencias con el Python del entorno |
| No se abre PySide6 | Reinstala dependencias con `pip install -r requirements.txt` |
| No se ve el icono de la aplicación | Conserva `iconos` junto a los módulos de la aplicación |
| No aparece el logo en el informe | Comprueba la plantilla y el logo JPEG seleccionados en Configuración → Plantillas |
| No puedo editar una medición | Selecciona una partida, no el capítulo; pulsa una celda distinta de Parcial |
| Un informe pide precios | Carga la base de origen o completa los precios del proyecto |
| El PDF no se abre | Ábrelo manualmente desde la ruta de guardado y comprueba la asociación de PDF en Windows |
| No se guarda | Comprueba permisos de escritura y que el archivo no esté bloqueado |
| No aparece una certificación en el informe | Selecciona la cabecera del mes y comprueba que tenga importes distintos de cero |
| No se interpreta una factura | Revisa las cabeceras y los avisos; si es escaneada, realiza OCR externo o introduce sus datos manualmente |
| Un importe de factura no se asigna | Usa Revisar líneas o reparte el importe en las celdas; los códigos ambiguos nunca se reparten automáticamente |

## 13. Licencia y precauciones

El menú **Información** se organiza en tres bloques separados por líneas:
nombre, versión, fecha de la versión y resumen del programa en gris; bases de
precios de referencia; y enlaces al repositorio, licencia y apoyo al proyecto.

En **Información → Repositorio en GitHub** puedes abrir el repositorio del
proyecto en el navegador. El menú no muestra datos personales de autoría.

En **Información → Bases de precios de referencia**, sitúa el puntero sobre
la opción para desplegar los enlaces de Andalucía (JA), Extremadura y Madrid.
Pulsa uno de ellos para abrir su web oficial en el navegador y consultar las
opciones de descarga.

En **Información → Licencia y responsabilidad…** puedes consultar el aviso MIT
y la limitación de responsabilidad.

Si deseas apoyar el mantenimiento del programa, usa **Información → Apoyar el
proyecto (Buy Me a Coffee)**. El repositorio de GitHub también muestra el
botón Sponsor con el mismo enlace.

Verifica profesionalmente todos los resultados antes de emplearlos en un
expediente o una decisión económica. Guarda copias de seguridad y protege los
datos de los proyectos; no los subas al repositorio de código.
