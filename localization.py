"""Traducciones de la interfaz y utilidades para aplicar el idioma seleccionado."""
from __future__ import annotations

import re



LANGUAGES = {
    "es": "Español",
    "en": "English",
    "fr": "Français",
}

_TEXT = {
    "Aceptar": ("OK", "OK"),
    "Aceptar y crear capítulo": ("Confirm and create chapter", "Valider et créer le chapitre"),
    "Aplicar parámetros y continuar →": ("Apply settings and continue →", "Appliquer les paramètres et continuer →"),
    "Asignar NTP": ("Assign NTP", "Associer une NTP"),
    "Añadir": ("Add", "Ajouter"),
    "Añadir selección o rama": ("Add selection or branch", "Ajouter la sélection ou la branche"),
    "Centros Asistenciales — abrir registro SICESS": ("Healthcare facilities — open SICESS register", "Établissements de santé — ouvrir le registre SICESS"),
    "Confirmar selección": ("Confirm selection", "Confirmer la sélection"),
    "Continuar con el análisis": ("Continue analysis", "Poursuivre l’analyse"),
    "Editar": ("Edit", "Modifier"),
    "Editar biblioteca de documentos…": ("Edit document library…", "Modifier la bibliothèque de documents…"),
    "Mostrar en los documentos": ("Show in documents", "Afficher dans les documents"),
    "Editar biblioteca de fichas…": ("Edit specification sheet library…", "Modifier la bibliothèque de fiches…"),
    "Editar documentación del estudio…": ("Edit study documentation…", "Modifier la documentation de l’étude…"),
    "Generar informe": ("Generate report", "Générer le rapport"),
    "Generar": ("Generate", "Générer"),
    "Generar anejo": ("Generate appendix", "Générer l’annexe"),
    "Generar PPTP": ("Generate technical specifications", "Générer le cahier des prescriptions"),
    "Generar Estudio de Seguridad y Salud": (
        "Generate Health and Safety Study",
        "Générer l’étude de sécurité et santé",
    ),
    "Guardar informe": ("Save report", "Enregistrer le rapport"),
    "Guardar justificación de precios": (
        "Save price justification",
        "Enregistrer la justification des prix",
    ),
    "Guardar planificación": ("Save schedule", "Enregistrer le planning"),
    "Guardar RCDs en el proyecto": ("Save construction waste in the project", "Enregistrer les déchets de chantier dans le projet"),
    "Guardar anejo…": ("Save appendix…", "Enregistrer l’annexe…"),
    "Aplicar K al presupuesto": ("Apply K to budget", "Appliquer K au budget"),
    "Aseguramiento de la calidad": ("Quality assurance", "Assurance qualité"),
    "Editar fichas del anejo…": ("Edit appendix sheets…", "Modifier les fiches de l’annexe…"),
    "Completar propuestas": ("Fill in suggestions", "Compléter les propositions"),
    "Añadir ensayo a la UO": ("Add test to work item", "Ajouter un essai au poste"),
    "Quitar filas seleccionadas": ("Remove selected rows", "Retirer les lignes sélectionnées"),
    "Confirmar revisión": ("Confirm review", "Confirmer la vérification"),
    "Insertar ensayos en el presupuesto": ("Add tests to the estimate", "Ajouter les essais au devis"),
    "Generar anejo…": ("Generate appendix…", "Générer l’annexe…"),
    "Guardar apariencia": ("Save appearance", "Enregistrer l’apparence"),
    "Guardar apodo": ("Save nickname", "Enregistrer le pseudonyme"),
    "Guardar preferencias": ("Save preferences", "Enregistrer les préférences"),
    "Quitar de la lista": ("Remove from list", "Retirer de la liste"),
    "Ver NTP oficial": ("Open official NTP", "Ouvrir la NTP officielle"),
    "Recalcular con las bases cargadas": ("Recalculate using loaded price databases", "Recalculer avec les bases de prix chargées"),
    "Ver tabla IFC 4.3 → BCCA": ("View IFC 4.3 → BCCA mapping", "Afficher la correspondance IFC 4.3 → BCCA"),
    "Elegir partida por código…": ("Choose item by code…", "Choisir un poste par code…"),
    "Guardar regla para este tipo IFC…": ("Save rule for this IFC type…", "Enregistrer la règle pour ce type IFC…"),
    "Introducir cantidad…": ("Enter quantity…", "Saisir une quantité…"),
    "Incorporar mediciones al presupuesto": ("Add measurements to estimate", "Ajouter les métrés au devis"),
    "Material": ("Material", "Matériau"),
    "Maquinaria": ("Equipment", "Matériel"),
    "Mano": ("Labour", "Main-d’œuvre"),
    "Guardar planificación en plantilla": ("Save schedule using template", "Enregistrer le planning avec le modèle"),
    "Ver detalle completo": ("View full details", "Afficher le détail complet"),
    "Vínculos LER–BCCA…": ("LER–BCCA links…", "Correspondances LER–BCCA…"),
    "Generar estudio RCDs": ("Generate construction waste study", "Générer l’étude des déchets de chantier"),
    "Condicionantes externos…": ("External constraints…", "Contraintes externes…"),
    "Normativa y NTP…": ("Regulations and NTP…", "Réglementation et NTP…"),
    "Condiciones técnicas…": ("Technical conditions…", "Conditions techniques…"),
    "Revisar propuesta de unidades…": ("Review proposed items…", "Vérifier les postes proposés…"),
    "Aislar selección": ("Isolate selection", "Isoler la sélection"),
    "Bajar": ("Move down", "Descendre"),
    "Duplicar": ("Duplicate", "Dupliquer"),
    "Encuadrar": ("Fit view", "Cadrer la vue"),
    "Expandir / contraer": ("Expand / collapse", "Développer / réduire"),
    "Fantasma": ("Ghost mode", "Mode fantôme"),
    "Invertir corte": ("Invert section", "Inverser la coupe"),
    "Mostrar todo": ("Show all", "Tout afficher"),
    "Nueva partida": ("New item", "Nouveau poste"),
    "Nuevo capítulo": ("New chapter", "Nouveau chapitre"),
    "Subir": ("Move up", "Monter"),
    "Añadir referencia": ("Add reference", "Ajouter la référence"),
    "Incluir macro de búsqueda de pendientes": (
        "Include pending-items search macro", "Inclure la macro de recherche des éléments en attente",
    ),
    "Resumen de la actuación": ("Work summary", "Résumé des travaux"),
    "Se toma inicialmente del resumen guardado en PPTP; puedes editarlo aquí.": (
        "Initially taken from the summary saved in PPTP; you can edit it here.",
        "Repris initialement du résumé enregistré dans le PPTP ; vous pouvez le modifier ici.",
    ),
    "Consultas": ("References", "Références"),
    "Instalaciones gestoras/productoras de residuos": (
        "Waste management/production facilities",
        "Installations de gestion/production de déchets",
    ),
    "Buscador de {kind}": ("{kind} search", "Recherche {kind}"),
    "Buscar por código o texto:": ("Search by code or text:", "Rechercher par code ou texte :"),
    "Ver ficha oficial": ("Open official entry", "Ouvrir la fiche officielle"),
    "Abrir PDF": ("Open PDF", "Ouvrir le PDF"),
    "{count} de {total} referencias": ("{count} of {total} references", "{count} références sur {total}"),
    "Referencia abierta en el navegador.": (
        "Reference opened in the browser.", "Référence ouverte dans le navigateur.",
    ),
    "Catálogo local. Comprueba en la fuente oficial la vigencia y aplicabilidad.": (
        "Local catalogue. Check validity and applicability with the official source.",
        "Catalogue local. Vérifiez la validité et l’applicabilité auprès de la source officielle.",
    ),
    "Comité": ("Committee", "Comité"),
    "Año": ("Year", "Année"),
    "Estado": ("Status", "État"),
    "Título": ("Title", "Titre"),
    "CPV": ("CPV", "CPV"),
    "Código CPV": ("CPV code", "Code CPV"),
    "Códigos CPV de la obra (capítulo 45)": (
        "Work CPV codes (division 45)", "Codes CPV des travaux (division 45)",
    ),
    "Añadir CPV": ("Add CPV", "Ajouter un CPV"),
    "Guardar CPV": ("Save CPV", "Enregistrer les CPV"),
    "Escribe un código o una descripción para filtrar el capítulo 45 "
    "(Trabajos de construcción). Puedes añadir varios códigos CPV y quitar los "
    "seleccionados antes de guardar.": (
        "Type a code or description to filter division 45 (Construction work). "
        "You can add several CPV codes and remove selected ones before saving.",
        "Saisissez un code ou une description pour filtrer la division 45 "
        "(Travaux de construction). Vous pouvez ajouter plusieurs codes CPV "
        "et retirer les codes sélectionnés avant d’enregistrer.",
    ),
    "Selecciona un código CPV del capítulo 45 en el desplegable "
    "o escribe su código completo.": (
        "Select a CPV code from division 45 in the list or enter its complete code.",
        "Sélectionnez un code CPV de la division 45 dans la liste ou saisissez son code complet.",
    ),
    "Emplazamiento": ("Work location", "Emplacement des travaux"),
    "Municipios de la obra": ("Work municipalities", "Communes des travaux"),
    "Comunidad autónoma": ("Autonomous community", "Communauté autonome"),
    "Añadir municipio": ("Add municipality", "Ajouter une commune"),
    "Quitar seleccionados": ("Remove selected", "Retirer la sélection"),
    "Guardar emplazamiento": ("Save work location", "Enregistrer l’emplacement"),
    "Selecciona un municipio del desplegable; si hay varios con el mismo "
    "nombre, elige también su provincia.": (
        "Select a municipality from the list; if several share its name, "
        "also choose its province.",
        "Sélectionnez une commune dans la liste ; si plusieurs portent le même nom, "
        "choisissez aussi sa province.",
    ),
    "Escribe para filtrar el desplegable, selecciona un municipio y pulsa "
    "Añadir municipio. Puedes añadir varios. La provincia y la comunidad autónoma "
    "se completan automáticamente desde CMUN y CPRO.": (
        "Type to filter the list, select a municipality and click Add municipality. "
        "You can add several. Province and autonomous community are filled in "
        "automatically from CMUN and CPRO.",
        "Saisissez du texte pour filtrer la liste, sélectionnez une commune et cliquez "
        "sur Ajouter une commune. Vous pouvez en ajouter plusieurs. La province et "
        "la communauté autonome sont renseignées automatiquement depuis CMUN et CPRO.",
    ),
    "Deshacer": ("Undo", "Annuler"),
    "Sin cambios pendientes": ("No pending changes", "Aucune modification en attente"),
    "Cambios sin guardar": ("Unsaved changes", "Modifications non enregistrées"),
    "Guardar el proyecto JSON (Ctrl+S). No modifica el BC3 original.": (
        "Save the JSON project (Ctrl+S). Does not modify the original BC3.",
        "Enregistrer le projet JSON (Ctrl+S). Ne modifie pas le BC3 original.",
    ),
    "Deshacer la última acción del proyecto (Ctrl+Z). Hasta 50 acciones.": (
        "Undo the last project action (Ctrl+Z). Up to 50 actions.",
        "Annuler la dernière action du projet (Ctrl+Z). Jusqu'à 50 actions.",
    ),
    "No hay acciones que deshacer.": ("There are no actions to undo.", "Aucune action à annuler."),
    "Última acción deshecha. Guarda el proyecto para conservar este estado.": (
        "Last action undone. Save the project to keep this state.",
        "Dernière action annulée. Enregistrez le projet pour conserver cet état.",
    ),
    "Edición pendiente": ("Pending edit", "Modification en cours"),
    "Confirma la celda con Intro o cancélala con Escape antes de guardar el proyecto.": (
        "Confirm the cell with Enter or cancel it with Escape before saving the project.",
        "Validez la cellule avec Entrée ou annulez avec Échap avant d'enregistrer le projet.",
    ),
    "Buscar en el proyecto:": ("Search project:", "Rechercher dans le projet :"),
    "Expandir o contraer todos los capítulos y partidas.": (
        "Expand or collapse all chapters and items.",
        "Développer ou réduire tous les chapitres et postes.",
    ),
    "Repositorio en GitHub": ("GitHub repository", "Dépôt GitHub"),
    "Repositorio abierto en el navegador.": (
        "Repository opened in the browser.", "Dépôt ouvert dans le navigateur.",
    ),
    "Archivo": ("File", "Fichier"),
    "Nuevo proyecto": ("New project", "Nouveau projet"),
    "Importar presupuesto BC3…": ("Import BC3 budget…", "Importer un budget BC3…"),
    "Añadir base de referencia BCCA…": ("Add BCCA reference database…", "Ajouter une base de référence BCCA…"),
    "Quitar base de referencia…": ("Remove reference database…", "Retirer la base de référence…"),
    "Abrir proyecto (JSON)…": ("Open project (JSON)…", "Ouvrir un projet (JSON)…"),
    "Guardar proyecto (JSON)…": ("Save project (JSON)…", "Enregistrer le projet (JSON)…"),
    "Guardar como proyecto colaborativo…": (
        "Save as collaborative project…",
        "Enregistrer comme projet collaboratif…",
    ),
    "Recuperar copia de seguridad…": (
        "Restore a backup…",
        "Restaurer une sauvegarde…",
    ),
    "Recuperar copia de seguridad": (
        "Restore a backup",
        "Restaurer une sauvegarde",
    ),
    "Copias de seguridad de proyectos (*.zip)": (
        "Project backups (*.zip)",
        "Sauvegardes de projets (*.zip)",
    ),
    "Se abrirá la copia como un proyecto nuevo; el original no se modificará. ¿Continuar?": (
        "The backup will open as a new project; the original will not be modified. Continue?",
        "La sauvegarde sera ouverte comme un nouveau projet ; l'original ne sera pas modifié. Continuer ?",
    ),
    "Configuración…": ("Settings…", "Paramètres…"),
    "Costes Indirectos (%)": ("Indirect costs (%)", "Coûts indirects (%)"),
    "Precio directo": ("Direct price", "Prix direct"),
    "Exportar": ("Export", "Exporter"),
    "Exportar presupuesto a ODS…": ("Export budget to ODS…", "Exporter le budget au format ODS…"),
    "Exportar presupuesto a CSV…": ("Export budget to CSV…", "Exporter le budget au format CSV…"),
    "Exportar presupuesto a BC3…": ("Export budget to BC3…", "Exporter le budget au format BC3…"),
    "Exportar mediciones a CSV…": ("Export measurements to CSV…", "Exporter les métrés en CSV…"),
    "Informes": ("Reports", "Rapports"),
    "Exportar recursos a ODS…": ("Export resources to ODS…", "Exporter les ressources au format ODS…"),
    "Exportar recursos a CSV…": ("Export resources to CSV…", "Exporter les ressources au format CSV…"),
    "Exportar descompuestos a ODS…": ("Export breakdowns to ODS…", "Exporter les décompositions au format ODS…"),
    "Exportar descompuestos a CSV…": ("Export breakdowns to CSV…", "Exporter les décompositions au format CSV…"),
    "Exportar informe económico a ODS…": ("Export economic report to ODS…", "Exporter un rapport économique au format ODS…"),
    "Exportar informe económico a ODS": ("Export economic report to ODS", "Exporter un rapport économique au format ODS"),
    "Exportar informe económico a CSV…": ("Export economic report to CSV…", "Exporter un rapport économique au format CSV…"),
    "Exportar informe económico a CSV": ("Export economic report to CSV", "Exporter un rapport économique au format CSV"),
    "Selecciona el informe": ("Select a report", "Sélectionnez un rapport"),
    "Herramientas": ("Tools", "Outils"),
    "Redacción": ("Preparation", "Rédaction"),
    "Seguimiento": ("Monitoring", "Suivi"),
    "Utilidades": ("Utilities", "Utilitaires"),
    "Documentación SDA": ("DPS documentation", "Documentation SAD"),
    "Elegir carpeta…": ("Choose folder…", "Choisir un dossier…"),
    "Seleccionar tarifa CSV…": ("Select CSV price list…", "Sélectionner un tarif CSV…"),
    "Solo seleccionadas": ("Selected only", "Sélection uniquement"),
    "Limpiar cantidades": ("Clear quantities", "Effacer les quantités"),
    "Generar documento…": ("Generate document…", "Générer le document…"),
    "Cargar datos": ("Load data", "Charger les données"),
    "Abrir documento": ("Open document", "Ouvrir le document"),
    "Actualizar": ("Refresh", "Actualiser"),
    "PPTP (BCCA · Junta de Andalucía)": (
        "PPTP (BCCA · Junta de Andalucía)", "PPTP (BCCA · Junta de Andalucía)",
    ),
    "Seguridad y salud (BCCA · Junta de Andalucía)": (
        "Health and safety (BCCA · Junta de Andalucía)",
        "Sécurité et santé (BCCA · Junta de Andalucía)",
    ),
    "Criterios del artículo 4.1 de la LPRL": (
        "Criteria under section 4.1 of the Spanish Occupational Risk Prevention Act",
        "Critères de l’article 4.1 de la loi espagnole sur la prévention des risques professionnels",
    ),
    "Revisar propuesta de unidades de Seguridad y Salud...": (
        "Review Health and Safety item proposal...",
        "Examiner la proposition d’unités de sécurité et de santé...",
    ),
    "Propuesta de unidades de Seguridad y Salud": (
        "Health and Safety item proposal", "Proposition d’unités de sécurité et de santé",
    ),
    "Condicionantes externos...": ("External conditions...", "Contraintes externes..."),
    "Condicionantes externos": ("External conditions", "Contraintes externes"),
    "Guardar condicionantes": ("Save conditions", "Enregistrer les contraintes"),
    "Condicionante": ("Condition", "Contrainte"),
    "Descripción / observaciones": ("Description / remarks", "Description / observations"),
    "Aplicabilidad": ("Applicability", "Applicabilité"),
    "Pendiente": ("Pending", "À examiner"),
    "Tráfico": ("Traffic", "Circulation"),
    "Peatones y terceros": ("Pedestrians and third parties", "Piétons et tiers"),
    "Servicios afectados": ("Affected utilities", "Réseaux affectés"),
    "Terreno": ("Ground", "Terrain"),
    "Condiciones ambientales": ("Environmental conditions", "Conditions environnementales"),
    "Instalaciones provisionales": ("Temporary facilities", "Installations provisoires"),
    "Centro asistencial": ("Care center", "Centre de soins"),
    "Coordinación de seguridad y salud": (
        "Health and safety coordination", "Coordination de sécurité et de santé",
    ),
    "Tipo de tráfico, cortes, desvíos y restricciones.": (
        "Traffic type, closures, diversions and restrictions.",
        "Type de circulation, fermetures, déviations et restrictions.",
    ),
    "Afección a peatones, residentes, comercios y accesibilidad.": (
        "Effects on pedestrians, residents, businesses and accessibility.",
        "Incidences sur les piétons, les riverains, les commerces et l’accessibilité.",
    ),
    "Redes, instalaciones y verificaciones necesarias.": (
        "Networks, utilities and required checks.", "Réseaux, installations et contrôles nécessaires.",
    ),
    "Terreno, pendientes, huecos, excavaciones o estabilidad.": (
        "Ground, slopes, openings, excavations or stability.",
        "Terrain, pentes, ouvertures, excavations ou stabilité.",
    ),
    "Calor, lluvia, viento, polvo, ruido u otras exposiciones.": (
        "Heat, rain, wind, dust, noise or other exposures.",
        "Chaleur, pluie, vent, poussière, bruit ou autres expositions.",
    ),
    "Casetas, aseos, electricidad, acopios y accesos.": (
        "Site cabins, toilets, electricity, storage and access.",
        "Bungalows, sanitaires, électricité, stockages et accès.",
    ),
    "Centro de referencia y teléfono de emergencia.": (
        "Referral care center and emergency telephone.", "Centre de référence et téléphone d’urgence.",
    ),
    "CSS durante la ejecución, si procede.": (
        "Health and safety coordinator during construction, if applicable.",
        "Coordonnateur de sécurité et de santé pendant les travaux, le cas échéant.",
    ),
    "Generar estudio completo": (
        "Generate full study", "Générer l’étude complète",
    ),
    "Presupuesto de ejecución por contrata con IVA > 450.759,08 €: {amount}.": (
        "Contract execution budget including VAT > €450,759.08: {amount}.",
        "Budget d’exécution du contrat TTC > 450 759,08 € : {amount}.",
    ),
    "Duración > 30 días laborables y más de 20 trabajadores simultáneos: "
    "{days} días; máximo estimado {workers} trabajadores/día.": (
        "Duration > 30 working days and more than 20 workers at the same time: "
        "{days} days; estimated peak {workers} workers/day.",
        "Durée > 30 jours ouvrables et plus de 20 travailleurs simultanément : "
        "{days} jours ; pic estimé {workers} travailleurs/jour.",
    ),
    "Volumen estimado de mano de obra > 500 jornadas: {days} jornadas.": (
        "Estimated labor volume > 500 workdays: {days} workdays.",
        "Volume estimé de main-d’œuvre > 500 journées : {days} journées.",
    ),
    "Obra de túneles, galerías, conducciones subterráneas o presas: {detected}.": (
        "Tunnel, gallery, underground pipeline or dam works: {detected}.",
        "Travaux de tunnels, galeries, conduites souterraines ou barrages : {detected}.",
    ),
    "Sí": ("Yes", "Oui"),
    "No": ("No", "Non"),
    "Según los criterios marcados, procede un Estudio de Seguridad y Salud.": (
        "The marked criteria indicate that a Health and Safety Study is required.",
        "Les critères cochés indiquent qu’une étude de sécurité et de santé est requise.",
    ),
    "Según los criterios marcados, procede un Estudio Básico de Seguridad y Salud.": (
        "None of the criteria are met; a Basic Health and Safety Study is required.",
        "Aucun critère n’est rempli ; une étude de base de sécurité et de santé est requise.",
    ),
    "Estimación automática basada en los rendimientos de mano de obra del presupuesto "
    "y la planificación guardada. La detección del tipo de obra se basa en sus descripciones. "
    "Comprueba especialmente la concurrencia real de trabajadores. La selección de casillas es editable.": (
        "Automatic estimate based on budget labor outputs and the saved schedule. "
        "Work type is detected from the budget descriptions. In particular, verify the actual number "
        "of workers present at the same time. Checkbox selections can be changed.",
        "Estimation automatique basée sur les rendements de main-d’œuvre du budget et le planning "
        "enregistré. Le type d’ouvrage est détecté à partir de ses descriptions. Vérifiez en particulier "
        "le nombre réel de travailleurs présents simultanément. Les cases peuvent être modifiées.",
    ),
    "Verde: fichas utilizadas y carpetas que las contienen.": (
        "Green: used sheets and their containing folders.",
        "Vert : fiches utilisées et dossiers qui les contiennent.",
    ),
    "Amarillo: referencia editable que no se exporta. Blanco: prescripciones editables.": (
        "Yellow: editable reference, not exported. White: editable specifications.",
        "Jaune : référence modifiable, non exportée. Blanc : prescriptions modifiables.",
    ),
    "Referencia (no se exporta)": ("Reference (not exported)", "Référence (non exportée)"),
    "Registro de cambios": ("Change log", "Historique des modifications"),
    "Aplicar revisión de precios": ("Apply price revision", "Appliquer la révision des prix"),
    "Hasta dos años se justifica automáticamente la no revisión. En días se usa "
    "el inicio de la planificación; sin él o con un plazo no reconocible, revisa "
    "la justificación manualmente. Superar dos años no activa la revisión.": (
        "Up to two years, the non-revision reason is filled automatically. For days, the planning "
        "start is used; without it or with an unrecognized duration, review the justification "
        "manually. Exceeding two years does not enable revision.",
        "Jusqu'à deux ans, le motif de non-révision est rempli automatiquement. Pour les jours, "
        "le début du planning est utilisé ; sans cette date ou avec une durée non reconnue, "
        "vérifiez la justification manuellement. Dépasser deux ans n'active pas la révision.",
    ),
    "La fecha de inicio para la revisión de precios no es válida.": (
        "The start date for price revision is invalid.",
        "La date de début pour la révision des prix n'est pas valide.",
    ),
    "Fórmula de revisión de precios": ("Price revision formula", "Formule de révision des prix"),
    "Justificación": ("Justification", "Justification"),
    "Justificación de aplicación de revisión": (
        "Justification for applying price revision", "Justification de l'application de la révision",
    ),
    "La no revisión se propone con su justificación para plazos de hasta dos años. "
    "Puedes marcar la revisión indicando fórmula y justificación de aplicación. "
    "La decisión requiere comprobación técnica y contractual.": (
        "For durations up to two years, no revision is proposed with a justification. "
        "You can enable revision by providing a formula and application justification. "
        "The decision requires technical and contractual review.",
        "Pour les durées allant jusqu'à deux ans, la non-révision est proposée avec sa justification. "
        "Vous pouvez activer la révision en indiquant une formule et une justification d'application. "
        "La décision nécessite une vérification technique et contractuelle.",
    ),
    "Justificación de no aplicación de revisión": (
        "Justification for not applying price revision", "Justification de l'absence de révision des prix",
    ),
    "La revisión y la fórmula requieren comprobación técnica y contractual; "
    "no se determinan automáticamente por importe o duración.": (
        "Price revision and its formula require technical and contractual review; "
        "they are not determined automatically by amount or duration.",
        "La révision et sa formule nécessitent une vérification technique et contractuelle ; "
        "elles ne sont pas déterminées automatiquement selon le montant ou la durée.",
    ),
    "La opción de revisión de precios debe ser verdadera o falsa.": (
        "The price revision option must be true or false.",
        "L'option de révision des prix doit être vraie ou fausse.",
    ),
    "El documento contiene un {{else}} sin {{#if}} o repetido.": (
        "The document contains an unmatched or repeated {{else}}.",
        "Le document contient un {{else}} sans {{#if}} ou répété.",
    ),
    "El documento contiene un {{/if}} sin {{#if}}.": (
        "The document contains a {{/if}} without a {{#if}}.",
        "Le document contient un {{/if}} sans {{#if}}.",
    ),
    "El documento contiene un {{#if}} sin cerrar con {{/if}}.": (
        "The document contains a {{#if}} not closed by {{/if}}.",
        "Le document contient un {{#if}} non fermé par {{/if}}.",
    ),
    "Versión": ("Version", "Version"),
    "Último autor": ("Last author", "Dernier auteur"),
    "Autor del cambio": ("Change author", "Auteur de la modification"),
    "Fecha del cambio (DD/MM/AAAA)": ("Change date (DD/MM/YYYY)", "Date de modification (JJ/MM/AAAA)"),
    "Descripción del cambio (opcional)": ("Change description (optional)", "Description de la modification (facultative)"),
    "Indica el autor y la fecha del cambio antes de guardar.": (
        "Enter the change author and date before saving.",
        "Indiquez l'auteur et la date de la modification avant d'enregistrer.",
    ),
    "La fecha del cambio debe ser una fecha válida con formato DD/MM/AAAA.": (
        "The change date must be a valid date in DD/MM/YYYY format.",
        "La date de modification doit être une date valide au format JJ/MM/AAAA.",
    ),
    "La fecha del cambio debe tener formato DD/MM/AAAA.": (
        "The change date must use DD/MM/YYYY format.",
        "La date de modification doit être au format JJ/MM/AAAA.",
    ),
    "Los datos del cambio no admiten saltos de línea, barras verticales ni comillas triples.": (
        "Change details cannot contain line breaks, vertical bars or triple quotes.",
        "Les informations de modification ne peuvent contenir ni sauts de ligne, ni barres verticales, ni triples guillemets.",
    ),
    "No modifiques las entradas anteriores del registro de cambios.": (
        "Do not modify existing change log entries.",
        "Ne modifiez pas les entrées précédentes de l'historique.",
    ),
    "El registro de cambios debe conservarse al principio de la ficha.": (
        "The change log must remain at the start of the sheet.",
        "L'historique des modifications doit rester au début de la fiche.",
    ),
    "El registro de cambios no tiene un bloque informativo válido.": (
        "The change log does not have a valid informational block.",
        "L'historique des modifications ne comporte pas de bloc informatif valide.",
    ),
    "El registro de cambios no tiene un cierre válido.": (
        "The change log does not have a valid closing delimiter.",
        "L'historique des modifications ne comporte pas de délimiteur de fin valide.",
    ),
    "El registro de cambios contiene una entrada no válida.": (
        "The change log contains an invalid entry.",
        "L'historique des modifications contient une entrée non valide.",
    ),
    "Las versiones del registro de cambios deben ser consecutivas.": (
        "Change log versions must be consecutive.",
        "Les versions de l'historique des modifications doivent être consécutives.",
    ),
    'Edita el texto dentro de las comillas triples del panel amarillo sin añadir '
    'ni eliminar bloques. Para añadir bloques utiliza el panel de prescripciones.': (
        "Edit the text inside the yellow panel's triple quotes without adding or removing blocks. "
        "To add blocks, use the specifications panel.",
        "Modifiez le texte entre les triples guillemets du panneau jaune sans ajouter ni supprimer "
        "de blocs. Pour ajouter des blocs, utilisez le panneau des prescriptions.",
    ),
    "Prescripciones de la ficha": ("Sheet specifications", "Prescriptions de la fiche"),
    "Editar biblioteca de fichas...": ("Edit sheet library...", "Modifier la bibliothèque de fiches..."),
    "Nueva ficha...": ("New sheet...", "Nouvelle fiche..."),
    "Renombrar ficha...": ("Rename sheet...", "Renommer la fiche..."),
    "Nueva ficha": ("New sheet", "Nouvelle fiche"),
    "Renombrar ficha": ("Rename sheet", "Renommer la fiche"),
    "Nombre de ficha (CÓDIGO-Descripción.md):": (
        "Sheet name (CODE-Description.md):", "Nom de fiche (CODE-Description.md) :",
    ),
    "No se pudo crear la ficha": ("Could not create sheet", "Impossible de créer la fiche"),
    "No se pudo renombrar la ficha": ("Could not rename sheet", "Impossible de renommer la fiche"),
    "Selecciona una carpeta terminal que ya contenga fichas Markdown.": (
        "Select a leaf folder that already contains Markdown sheets.",
        "Sélectionnez un dossier terminal contenant déjà des fiches Markdown.",
    ),
    "Selecciona una ficha Markdown de una carpeta terminal.": (
        "Select a Markdown sheet in a leaf folder.",
        "Sélectionnez une fiche Markdown dans un dossier terminal.",
    ),
    "Biblioteca de fichas PPTP": ("PPTP sheet library", "Bibliothèque de fiches PPTP"),
    "Biblioteca de fichas de Seguridad y Salud": (
        "Health and Safety sheet library", "Bibliothèque de fiches Sécurité et Santé",
    ),
    "Información básica del Estudio de Seguridad y Salud": (
        "Basic Health and Safety Plan information",
        "Informations de base du Plan de sécurité et de santé",
    ),
    "Centros Asistenciales": ("Healthcare Facilities", "Établissements de santé"),
    "Texto libre": ("Free text", "Texte libre"),
    "Tabla SICESS": ("SICESS table", "Tableau SICESS"),
    "Pasar tabla a texto": ("Convert table to text", "Convertir le tableau en texte"),
    "Nombre": ("Name", "Nom"),
    "Ámbito": ("Scope", "Portée"),
    "Dep. funcional": ("Managing organization", "Organisme gestionnaire"),
    "Sistema Sanitario Público Andaluz": (
        "Andalusian Public Health System", "Système de santé public andalou",
    ),
    "Zona Básica de Salud": ("Basic health area", "Zone de santé de base"),
    "Es C. Hospitalario": ("Hospital complex", "Complexe hospitalier"),
    "Vía": ("Street type", "Type de voie"),
    "Domicilio": ("Street address", "Adresse"),
    "Nº": ("No.", "Nº"),
    "Escalera": ("Staircase", "Escalier"),
    "Piso": ("Floor", "Étage"),
    "Puerta": ("Door", "Porte"),
    "CP": ("Postcode", "Code postal"),
    "Provincia": ("Province", "Province"),
    "Municipio": ("Municipality", "Commune"),
    "Teléfono": ("Telephone", "Téléphone"),
    "Eliminar": ("Delete", "Supprimer"),
    "¿Eliminar el centro seleccionado?": (
        "Delete the selected healthcare facility ?", "Supprimer l'établissement sélectionné ?",
    ),
    "¿Sustituir el texto libre por el texto generado desde la tabla?": (
        "Replace the free text with the text generated from the table?",
        "Remplacer le texte libre par le texte généré à partir du tableau ?",
    ),
    "Rellena este apartado con la información del registro SICESS de la Junta de Andalucía "
    "(al menos Hospitales Generales y Centros de Salud).": (
        "Fill in this section using the Junta de Andalucía SICESS register (at least General "
        "Hospitals and Health Centres).",
        "Renseignez cette section à partir du registre SICESS de la Junta de Andalucía "
        "(au moins les hôpitaux généraux et les centres de santé).",
    ),
    "Registro SICESS abierto en el navegador.": (
        "SICESS register opened in the browser.",
        "Registre SICESS ouvert dans le navigateur.",
    ),
    "Selecciona un archivo .md para verlo y editarlo.": (
        "Select a .md file to view and edit it.",
        "Sélectionnez un fichier .md pour le consulter et le modifier.",
    ),
    "Este archivo no se puede editar aquí.": (
        "This file cannot be edited here.", "Ce fichier ne peut pas être modifié ici.",
    ),
    "Selecciona un archivo Markdown.": (
        "Select a Markdown file.", "Sélectionnez un fichier Markdown.",
    ),
    "¿Quieres guardar los cambios de esta ficha?": (
        "Do you want to save changes to this sheet?",
        "Voulez-vous enregistrer les modifications de cette fiche ?",
    ),
    "No se pudo guardar": ("Could not save", "Enregistrement impossible"),
    "Biblioteca guardada": ("Library saved", "Bibliothèque enregistrée"),
    "Plazo de garantía (con unidad)": ("Warranty period (with unit)", "Délai de garantie (avec unité)"),
    "Plazo de ejecución (con unidad)": ("Execution period (with unit)", "Délai d'exécution (avec unité)"),
    "Entidad": ("Organization", "Organisme"),
    "Niveles del índice (1–6)": ("Contents levels (1–6)", "Niveaux du sommaire (1–6)"),
    "Los niveles del índice deben ser un entero entre 1 y 6.": (
        "Contents levels must be an integer between 1 and 6.",
        "Le nombre de niveaux du sommaire doit être un entier entre 1 et 6.",
    ),
    "Aceptar y generar": ("Accept and generate", "Accepter et générer"),
    "Atrás": ("Back", "Précédent"),
    "Partidas sin coincidencia": ("Unmatched items", "Postes sans correspondance"),
    "Disposiciones técnicas legales": ("Technical legal provisions", "Dispositions techniques légales"),
    "Partida del presupuesto": ("Budget item", "Poste du budget"),
    "Código y nombre de ficha": ("Sheet code and name", "Code et nom de la fiche"),
    "Referencia": ("Reference", "Référence"),
    "Condición de aplicación": ("Application condition", "Condition d'application"),
    "Añadir otra ficha a la partida": ("Add another sheet to this item", "Ajouter une autre fiche au poste"),
    "Revisa los datos del proyecto antes de continuar.": (
        "Review the project data before continuing.", "Vérifiez les données du projet avant de continuer.",
    ),
    "Resumen de las obras": ("Works summary", "Résumé des travaux"),
    "Fichas encontradas por código. Desmarca las que no procedan.": (
        "Sheets found by code. Uncheck those that do not apply.",
        "Fiches trouvées par code. Décochez celles qui ne conviennent pas.",
    ),
    "Doble clic en la segunda columna para elegir una ficha del índice.": (
        "Double-click the second column to choose a sheet from the index.",
        "Double-cliquez sur la deuxième colonne pour choisir une fiche de l'index.",
    ),
    "No hay coincidencias automáticas; asígnalas en el siguiente paso.": (
        "No automatic matches; assign sheets in the next step.",
        "Aucune correspondance automatique ; affectez les fiches à l'étape suivante.",
    ),
    "Los cambios aceptados de título, entidad y garantía se conservan en el proyecto.": (
        "Accepted changes to the title, organization and warranty are saved in the project.",
        "Les modifications acceptées du titre, de l'organisme et de la garantie sont conservées dans le projet.",
    ),
    "Plazo de ejecución obtenido de la planificación del proyecto, en días naturales.": (
        "Execution period from project planning, in calendar days.",
        "Délai d'exécution issu du planning du projet, en jours calendaires.",
    ),
    "No se ha realizado la planificación. Realiza Redacción → Planificación "
    "para obtener el plazo de ejecución. Mientras tanto, debes rellenarlo manualmente; "
    "no se asigna un plazo ficticio.": (
        "No planning has been performed. Use Preparation → Planning to obtain the execution period. "
        "In the meantime, enter it manually; no duration is invented.",
        "Aucun planning n'a été réalisé. Utilisez Rédaction → Planification pour obtenir le délai "
        "d'exécution. En attendant, renseignez-le manuellement ; aucune durée n'est inventée.",
    ),
    "Confirma ámbito, vigencia y condiciones de cada referencia. "
    "Las referencias «revision» no se marcan automáticamente. "
    "Las candidatas se proponen marcadas; desmarca las que no procedan.": (
        "Check each reference's scope, validity and conditions. References marked 'revision' "
        "are not checked automatically. Candidates are checked; uncheck those that do not apply.",
        "Vérifiez le champ, la validité et les conditions de chaque référence. Les références "
        "« revision » ne sont pas cochées automatiquement. Décochez les candidates non applicables.",
    ),
    "RCDs": ("Construction waste", "Déchets de chantier"),
    "Datos de cálculo": ("Calculation inputs", "Données de calcul"),
    "Llevar mediciones de demolición a transporte a vertedero": (
        "Copy demolition measurements to landfill transport",
        "Copier les métrés de démolition vers le transport en décharge",
    ),
    "Demoliciones a transporte a vertedero": (
        "Demolition to landfill transport", "Démolitions vers le transport en décharge",
    ),
    "Partida de destino": ("Destination item", "Poste de destination"),
    "Partida / medición de origen": ("Source item / measurement", "Poste / métré d'origine"),
    "Factor a m³": ("Conversion factor to m³", "Facteur de conversion en m³"),
    "Material / LER": ("Material / waste code", "Matériau / code déchet"),
    "Copiar mediciones y usar volúmenes en RCDs": (
        "Copy measurements and use volumes for waste",
        "Copier les métrés et utiliser les volumes pour les déchets",
    ),
    "Aceptar y revisar residuos": ("Accept and review waste", "Valider et vérifier les déchets"),
    "Generar informe RCDs": ("Generate waste report", "Générer le rapport de déchets"),
    "RCDs y capítulo Gestión de residuos guardados con el proyecto.": (
        "Waste data and waste management chapter saved with the project.",
        "Déchets et chapitre de gestion des déchets enregistrés avec le projet.",
    ),
    "LER (modelo ODS)": ("Waste code (ODS model)", "Code déchet (modèle ODS)"),
    "Residuo": ("Waste", "Déchet"),
    "Grupo": ("Group", "Groupe"),
    "Detectado en partidas / revisión": ("Detected in items / review", "Détecté dans les postes / révision"),
    "Tipología RCDs": ("Waste category", "Catégorie de déchets"),
    "Estimación volumen (m³)": ("Estimated volume (m³)", "Volume estimé (m³)"),
    "Precio gestión (€/m³)": ("Management price (€/m³)", "Prix de gestion (€/m³)"),
    "% presupuesto de obra": ("% of project budget", "% du budget du projet"),
    "Guardar los cambios RCDs en el proyecto (Ctrl+S).": (
        "Save waste changes in the project (Ctrl+S).",
        "Enregistrer les modifications des déchets dans le projet (Ctrl+S).",
    ),
    "Planificación": ("Planning", "Planification"),
    "Certificaciones": ("Certifications", "Situations de travaux"),
    "Facturación": ("Invoicing", "Facturation"),
    "Factura": ("Invoice", "Facture"),
    "Nombre del fichero (clic para abrir)": ("File name (click to open)", "Nom du fichier (cliquer pour ouvrir)"),
    "Guardar los cambios de facturación en el proyecto (Ctrl+S).": (
        "Save invoicing changes in the project (Ctrl+S).",
        "Enregistrer les modifications de facturation dans le projet (Ctrl+S).",
    ),
    "Carpeta de facturas PDF": ("PDF invoice folder", "Dossier des factures PDF"),
    "Continuar": ("Continue", "Continuer"),
    "Carpeta…": ("Folder…", "Dossier…"),
    "Leer PDF": ("Read PDFs", "Lire les PDF"),
    "Actualizar lectura": ("Refresh invoices", "Actualiser la lecture"),
    "Unificar recursos": ("Combine resources", "Regrouper les ressources"),
    "Solo lectura": ("Read only", "Lecture seule"),
    "Sumar recursos iguales entre partidas. Vista de solo lectura.": (
        "Sum identical resources across work items. Read-only view.",
        "Additionner les ressources identiques entre postes. Vue en lecture seule.",
    ),
    "Desactiva Unificar recursos para editar los importes.": (
        "Turn off Combine resources to edit amounts.",
        "Désactivez Regrouper les ressources pour modifier les montants.",
    ),
    "Página anterior": ("Previous page", "Page précédente"),
    "Página siguiente": ("Next page", "Page suivante"),
    "Zoom respecto al ancho del panel": ("Zoom relative to panel width", "Zoom relatif à la largeur du panneau"),
    "Abrir PDF externo": ("Open PDF externally", "Ouvrir le PDF en externe"),
    "Selecciona una factura para visualizar su PDF.": (
        "Select an invoice to view its PDF.",
        "Sélectionnez une facture pour afficher son PDF.",
    ),
    "No se pudo visualizar la factura:": (
        "Could not display the invoice:", "Impossible d'afficher la facture :",
    ),
    "Selecciona una carpeta y pulsa Actualizar lectura para cargar las facturas.": (
        "Select a folder and click Refresh invoices to load invoices.",
        "Sélectionnez un dossier et cliquez sur Actualiser la lecture pour charger les factures.",
    ),
    "Selecciona una carpeta con el botón Carpeta…": (
        "Select a folder using the Folder… button.",
        "Sélectionnez un dossier avec le bouton Dossier…",
    ),
    "Espera a que termine la lectura antes de cambiar de carpeta.": (
        "Wait for reading to finish before changing folders.",
        "Attendez la fin de la lecture avant de changer de dossier.",
    ),
    "No se encontraron PDF en la carpeta seleccionada.": (
        "No PDFs were found in the selected folder.",
        "Aucun PDF trouvé dans le dossier sélectionné.",
    ),
    "La selección ha cambiado. Vuelve a editar el importe.": (
        "The selection has changed. Edit the amount again.",
        "La sélection a changé. Modifiez à nouveau le montant.",
    ),
    "Doble clic en el importe de la factura seleccionada para vincularlo a un recurso. Enter confirma; Esc cancela. Los totales de la derecha corresponden al periodo acumulado.": (
        "Double-click the selected invoice amount to allocate it to a resource. Enter confirms; Esc cancels. Totals on the right use the cumulative period.",
        "Double-cliquez sur le montant de la facture sélectionnée pour l'affecter à une ressource. Entrée confirme ; Échap annule. Les totaux à droite correspondent à la période cumulée.",
    ),
    "Añadir factura": ("Add invoice", "Ajouter une facture"),
    "Editar factura": ("Edit invoice", "Modifier la facture"),
    "Eliminar factura": ("Delete invoice", "Supprimer la facture"),
    "Revisar líneas": ("Review lines", "Vérifier les lignes"),
    "Asociar factura a fila": ("Link invoice to row", "Associer la facture à la ligne"),
    "Periodo acumulado:": ("Cumulative period:", "Période cumulée :"),
    "Todo el proyecto": ("Whole project", "Ensemble du projet"),
    "Sin fecha válida": ("No valid date", "Sans date valide"),
    "Sin fecha": ("Undated", "Sans date"),
    "Acumulado": ("Cumulative", "Cumulé"),
    "Diferencia": ("Difference", "Différence"),
    "Filtrar costes: Material. Pulsar de nuevo para mostrar todos.": (
        "Filter costs: Materials. Click again to show all.",
        "Filtrer les coûts : Matériaux. Cliquez à nouveau pour tout afficher.",
    ),
    "Filtrar costes: Maquinaria. Pulsar de nuevo para mostrar todos.": (
        "Filter costs: Machinery. Click again to show all.",
        "Filtrer les coûts : Machines. Cliquez à nouveau pour tout afficher.",
    ),
    "Filtrar costes: RCDs. Pulsar de nuevo para mostrar todos.": (
        "Filter costs: Construction waste. Click again to show all.",
        "Filtrer les coûts : Déchets de chantier. Cliquez à nouveau pour tout afficher.",
    ),
    "Añadir coste": ("Add cost", "Ajouter un coût"),
    "Editar coste": ("Edit cost", "Modifier le coût"),
    "Eliminar coste": ("Delete cost", "Supprimer le coût"),
    "Previsto": ("Budgeted", "Prévu"),
    "Facturado": ("Invoiced", "Facturé"),
    "Restante": ("Remaining", "Restant"),
    "Nombre de columna": ("Column name", "Nom de colonne"),
    "Obra": ("Project", "Chantier"),
    "Expediente": ("Reference", "Dossier"),
    "Archivo PDF": ("PDF file", "Fichier PDF"),
    "Importe leído/declarado": ("Read/declared amount", "Montant lu/déclaré"),
    "Coste previsto (€)": ("Budgeted cost (€)", "Coût prévu (€)"),
    "Revisar líneas de factura": ("Review invoice lines", "Vérifier les lignes de facture"),
    "Partida leída": ("Read item", "Poste lu"),
    "Asignación": ("Allocation", "Affectation"),
    "Asignar al coste seleccionado": ("Allocate to selected cost", "Affecter au coût sélectionné"),
    "Desasignar": ("Unassign", "Désaffecter"),
    "Añadir línea": ("Add line", "Ajouter une ligne"),
    "Editar línea": ("Edit line", "Modifier la ligne"),
    "Eliminar línea": ("Delete line", "Supprimer la ligne"),
    "Editar línea de factura": ("Edit invoice line", "Modifier la ligne de facture"),
    "Información": ("About", "À propos"),
    "El presupuesto ya contiene un capítulo de esta especialidad no generado por la herramienta. Se conserva sin recalcular ni crear otro capítulo.": (
        "The budget already contains a chapter for this specialty not generated by the tool. It is preserved without recalculating or creating another chapter.",
        "Le budget contient déjà un chapitre de cette spécialité non généré par l'outil. Il est conservé sans recalcul ni création d'un autre chapitre.",
    ),
    "Versión {version} — {date}": ("Version {version} — {date}", "Version {version} — {date}"),
    "Presupuestos BC3, mediciones, planificación y certificaciones": (
        "BC3 budgets, measurements, planning and certifications",
        "Budgets BC3, métrés, planification et certifications",
    ),
    "Bases de precios de referencia": ("Reference price databases", "Bases de prix de référence"),
    "Andalucía (JA) — BCCA": ("Andalusia (JA) — BCCA", "Andalousie (JA) — BCCA"),
    "Extremadura — Base de precios": ("Extremadura — Price database", "Estrémadure — Base de prix"),
    "Madrid — Base de Datos de la Construcción": (
        "Madrid — Construction database", "Madrid — Base de données de la construction",
    ),
    "Base de precios abierta en el navegador.": (
        "Price database opened in the browser.", "Base de prix ouverte dans le navigateur.",
    ),
    "No se pudo abrir el navegador. Visita:\n{url}": (
        "Could not open the browser. Visit:\n{url}",
        "Impossible d'ouvrir le navigateur. Consultez :\n{url}",
    ),
    "No se pudo abrir el navegador:\n{error}\n\nVisita:\n{url}": (
        "Could not open the browser:\n{error}\n\nVisit:\n{url}",
        "Impossible d'ouvrir le navigateur :\n{error}\n\nConsultez :\n{url}",
    ),
    "Licencia y responsabilidad…": ("License and disclaimer…", "Licence et responsabilité…"),
    "Añadir un capítulo al presupuesto.": ("Add a chapter to the budget.", "Ajouter un chapitre au budget."),
    "Eliminar la partida o el capítulo seleccionado.": ("Delete the selected item or chapter.", "Supprimer le poste ou le chapitre sélectionné."),
    "Añadir al presupuesto la partida seleccionada en la base de referencia.": ("Add the selected reference item to the budget.", "Ajouter au budget le poste sélectionné dans la base de référence."),
    "Subir la partida o el capítulo seleccionado.": ("Move the selected item or chapter up.", "Monter le poste ou le chapitre sélectionné."),
    "Bajar la partida o el capítulo seleccionado.": ("Move the selected item or chapter down.", "Descendre le poste ou le chapitre sélectionné."),
    "Mostrar u ocultar el panel de la base de referencia.": ("Show or hide the reference database panel.", "Afficher ou masquer le panneau de la base de référence."),
    "Editar los datos de la partida seleccionada.": ("Edit the selected item's details.", "Modifier les données du poste sélectionné."),
    "Proyecto": ("Project", "Projet"),
    "Base de referencia": ("Reference database", "Base de référence"),
    "Capítulo": ("Chapter", "Chapitre"),
    "Código": ("Code", "Code"),
    "Unidad": ("Unit", "Unité"),
    "Unidad de obra": ("Work item", "Poste de travaux"),
    "Se muestran los primeros 500 recursos. Acota la búsqueda.": (
        "Showing the first 500 resources. Refine your search.",
        "Les 500 premières ressources sont affichées. Affinez la recherche.",
    ),
    "Resumen": ("Summary", "Résumé"),
    "Medición": ("Measurement", "Métré"),
    "Precio": ("Price", "Prix"),
    "Rendimiento": ("Performance", "Rendement"),
    "Tipo": ("Type", "Type"),
    "Texto": ("Text", "Texte"),
    "Importe": ("Amount", "Montant"),
    "Mediciones": ("Measurements", "Métrés"),
    "Texto de la partida": ("Item description", "Description du poste"),
    "Costes y rendimientos": ("Costs and performance", "Coûts et rendements"),
    "Añadir medición": ("Add measurement", "Ajouter un métré"),
    "Eliminar medición": ("Delete measurement", "Supprimer le métré"),
    "Pulsa sobre una celda para editarla.": ("Click a cell to edit it.", "Cliquez sur une cellule pour la modifier."),
    "Detalle de la selección": ("Selection details", "Détails de la sélection"),
    "Precio unit.": ("Unit price", "Prix unitaire"),
    "Cantidad": ("Quantity", "Quantité"),
    "Añadir la partida o el capítulo de referencia al presupuesto, o el precio básico al descompuesto seleccionado.": (
        "Add the reference item or chapter to the budget, or the basic price to the selected breakdown.",
        "Ajouter le poste ou le chapitre de référence au budget, ou le prix élémentaire à la décomposition sélectionnée.",
    ),
    "Subir el recurso, la partida o el capítulo seleccionado.": (
        "Move the selected resource, item or chapter up.",
        "Monter la ressource, le poste ou le chapitre sélectionné.",
    ),
    "Bajar el recurso, la partida o el capítulo seleccionado.": (
        "Move the selected resource, item or chapter down.",
        "Descendre la ressource, le poste ou le chapitre sélectionné.",
    ),
    "Doble clic en descripción, cantidad o precio unitario para editar el recurso. El rendimiento se edita con el botón ↻.": (
        "Double-click description, quantity or unit price to edit the resource. Edit performance with ↻.",
        "Double-cliquez sur la description, la quantité ou le prix unitaire pour modifier la ressource. Modifiez le rendement avec ↻.",
    ),
    "Selecciona una partida de destino en el presupuesto.": (
        "Select a destination work item in the budget.",
        "Sélectionnez un poste de destination dans le budget.",
    ),
    "Recurso existente": ("Existing resource", "Ressource existante"),
    "La partida ya contiene este código. Edita su cantidad en el descompuesto.": (
        "This work item already contains this code. Edit its quantity in the breakdown.",
        "Ce poste contient déjà ce code. Modifiez sa quantité dans la décomposition.",
    ),
    "La descripción no puede estar vacía.": (
        "The description cannot be empty.", "La description ne peut pas être vide.",
    ),
    "La cantidad debe ser positiva y el precio debe ser finito.": (
        "The quantity must be positive and the price must be finite.",
        "La quantité doit être positive et le prix doit être fini.",
    ),
    "No se pudo añadir el recurso": ("Could not add resource", "Impossible d'ajouter la ressource"),
    "No se pudo mover el recurso": ("Could not move resource", "Impossible de déplacer la ressource"),
    "Las líneas calculadas no se pueden mover.": (
        "Calculated rows cannot be moved.", "Les lignes calculées ne peuvent pas être déplacées.",
    ),
    "El recurso ya está en el extremo del descompuesto.": (
        "The resource is already at the end of the breakdown.",
        "La ressource est déjà à l'extrémité de la décomposition.",
    ),
    "Coste": ("Cost", "Coût"),
    "Doble clic en cantidad o precio unitario para modificar el coste. El rendimiento se edita con el botón ↻.": (
        "Double-click quantity or unit price to edit the cost. Performance is edited with the ↻ button.",
        "Double-cliquez sur la quantité ou le prix unitaire pour modifier le coût. Le rendement se modifie avec le bouton ↻.",
    ),
    "Pulsa en la columna Tipo para cambiar la naturaleza de una partida o recurso.": (
        "Click the Type column to change the kind of item or resource.",
        "Cliquez sur la colonne Type pour modifier la nature d'un poste ou d'une ressource.",
    ),
    "Capítulo / partida": ("Chapter / item", "Chapitre / poste"),
    "Ud / cantidad": ("Unit / quantity", "Unité / quantité"),
    "Rend. (h)": ("Performance (h)", "Rendement (h)"),
    "Total del presupuesto: 0,00 €": ("Budget total: €0.00", "Total du budget : 0,00 €"),
    "Quitar": ("Remove", "Retirer"),
    "Selecciona las bases a quitar:": ("Select the databases to remove:", "Sélectionnez les bases à retirer :"),
    "Selecciona un presupuesto .bc3": ("Select a .bc3 budget", "Sélectionnez un budget .bc3"),
    "Selecciona una o varias bases de precios .bc3": ("Select one or more .bc3 price databases", "Sélectionnez une ou plusieurs bases de prix .bc3"),
    "Abrir proyecto guardado": ("Open saved project", "Ouvrir un projet enregistré"),
    "Guardar proyecto": ("Save project", "Enregistrer le projet"),
    "Exportar presupuesto": ("Export budget", "Exporter le budget"),
    "Exportar mediciones": ("Export measurements", "Exporter les métrés"),
    "Exportar recursos": ("Export resources", "Exporter les ressources"),
    "Exportar descompuestos": ("Export breakdowns", "Exporter les décompositions"),
    "Hoja ODS": ("ODS spreadsheet", "Feuille ODS"),
    "Confirmar reemplazo": ("Confirm replacement", "Confirmer le remplacement"),
    "Selecciona una carpeta para el proyecto colaborativo": (
        "Select a folder for the collaborative project",
        "Sélectionnez un dossier pour le projet collaboratif",
    ),
    "Seleccionar carpeta para la estructura documental": (
        "Select a folder for the document structure",
        "Sélectionner un dossier pour la structure documentaire",
    ),
    "Descripción": ("Description", "Description"),
    "Configuración": ("Settings", "Paramètres"),
    "Preferencias de idioma": ("Language preferences", "Préférences linguistiques"),
    "Presupuesto vacío": ("Empty budget", "Budget vide"),
    "Sin bases": ("No databases", "Aucune base"),
    "Sin selección": ("No selection", "Aucune sélection"),
    "Icono de la aplicación": ("Application icon", "Icône de l'application"),
    "No se pudo abrir el proyecto": ("Could not open project", "Impossible d'ouvrir le projet"),
    "No se pudo guardar el proyecto": ("Could not save project", "Impossible d'enregistrer le projet"),
    "No se pudo generar el informe": ("Could not generate report", "Impossible de générer le rapport"),
    "Planificación guardada no válida": ("Saved planning is invalid", "Le planning enregistré n'est pas valide"),
    "Festivo": ("Holiday", "Jour férié"),
    "Parámetros": ("Parameters", "Paramètres"),
    "Valor no válido": ("Invalid value", "Valeur non valide"),
    "Sin partida seleccionada.": ("No item selected.", "Aucun poste sélectionné."),
    "Recursos": ("Resources", "Ressources"),
    "Descompuestos": ("Breakdowns", "Décompositions"),
    "Cuadro de precios 1 y 2 por capítulos": ("Price list 1 and 2 by chapters", "Bordereau de prix 1 et 2 par chapitres"),
    "Materiales": ("Materials", "Matériaux"),
    "Precios Auxiliares": ("Auxiliary prices", "Prix auxiliaires"),
    "Presupuesto mediciones": ("Measured budget", "Budget quantitatif"),
    "Presupuesto resumen": ("Budget summary", "Récapitulatif du budget"),
    "Resumen certificaciones": ("Certification summary", "Récapitulatif des situations"),
    "Certificaciones con mediciones": ("Certifications with measurements", "Situations avec métrés"),
    "Aplicación": ("Application", "Application"),
    "Configuración de informes": ("Report settings", "Paramètres des rapports"),
    "Título del proyecto": ("Project title", "Titre du projet"),
    "Expediente": ("Reference", "Référence"),
    "El título del proyecto no puede estar vacío.": (
        "The project title cannot be empty.",
        "Le titre du projet ne peut pas être vide.",
    ),
    "Autoría / nombre": ("Author / name", "Auteur / nom"),
    "Cargo / titulación": ("Role / title", "Fonction / titre"),
    "Entidad / servicio": ("Organization / department", "Organisme / service"),
    "Localidad": ("Location", "Localité"),
    "Texto de firma / fecha": ("Signature / date text", "Texte de signature / date"),
    "Empresa contratista": ("Contractor", "Entreprise titulaire"),
    "Representante de la empresa": ("Company representative", "Représentant de l'entreprise"),
    "Empresa constructora": ("Construction company", "Entreprise de construction"),
    "Responsable de la empresa constructora": (
        "Construction company representative", "Responsable de l'entreprise de construction",
    ),
    "Gastos generales (%)": ("Overheads (%)", "Frais généraux (%)"),
    "Beneficio industrial (%)": ("Industrial profit (%)", "Bénéfice industriel (%)"),
    "IVA (%)": ("VAT (%)", "TVA (%)"),
    "Baja de adjudicación (%)": ("Tender discount (%)", "Rabais d'adjudication (%)"),
    "Plantilla de cabecera y pie (ODT)": (
        "Header and footer template (ODT)",
        "Modèle d'en-tête et de pied de page (ODT)",
    ),
    "Examinar…": ("Browse…", "Parcourir…"),
    "Selecciona la plantilla de informes": (
        "Select the report template",
        "Sélectionner le modèle des rapports",
    ),
    "La plantilla aporta la cabecera y el pie de todos los informes de\n"
    "presupuesto y certificaciones. Déjala vacía para usar la incluida.\n"
    "GG y BI se aplican al PEM. En certificaciones, se deduce la baja\nantes del IVA. La baja no modifica el presupuesto de licitación.\n"
    "Guardar conserva estos datos para este proyecto y como valores\n"
    "iniciales de nuevos proyectos. Los proyectos guardados mantienen su configuración.": (
        "The template provides the header and footer for all budget and certification\n"
        "reports. Leave it empty to use the included template.\n"
        "Overheads and industrial profit apply to the construction budget. For certifications, "
        "the discount is deducted before VAT. The discount does not change the tender budget.\n"
        "Saving keeps these values for this project and as defaults for new projects. "
        "Saved projects retain their settings.",
        "Le modèle fournit l'en-tête et le pied de page de tous les rapports de budget et de\n"
        "situation. Laissez le champ vide pour utiliser le modèle inclus.\n"
        "Les frais généraux et le bénéfice industriel s'appliquent au montant des travaux. "
        "Pour les situations, le rabais est déduit avant la TVA. Le rabais ne modifie pas le budget d'appel d'offres.\n"
        "L'enregistrement conserve ces valeurs pour ce projet et comme valeurs par défaut des nouveaux projets. "
        "Les projets enregistrés gardent leurs paramètres.",
    ),
    "Cancelar": ("Cancel", "Annuler"),
    "Guardar": ("Save", "Enregistrer"),
    "Guardar informes": ("Save report settings", "Enregistrer les paramètres des rapports"),
    "Idioma": ("Language", "Langue"),
    "Español": ("Spanish", "Espagnol"),
    "El idioma se guarda como preferencia de la aplicación y se aplica inmediatamente.": (
        "The language is saved as an application preference and applied immediately.",
        "La langue est enregistrée comme préférence de l'application et appliquée immédiatement.",
    ),
    "Guardar idioma": ("Save language", "Enregistrer la langue"),
    "No se pudo guardar el idioma": ("Could not save language", "Impossible d'enregistrer la langue"),
    "Idioma cambiado": ("Language changed", "Langue modifiée"),
    "1. Parámetros": ("1. Parameters", "1. Paramètres"),
    "2. Secuencia y plan de trabajo": ("2. Sequence and work plan", "2. Séquence et planning des travaux"),
    "Festivos (no laborables)": ("Holidays (non-working days)", "Jours fériés (jours non ouvrés)"),
    "Fecha": ("Date", "Date"),
    "Fecha:": ("Date:", "Date :"),
    "Descripción:": ("Description:", "Description :"),
    "Fecha de inicio de obra (dd/mm/aaaa)": ("Project start date (dd/mm/yyyy)", "Date de début du chantier (jj/mm/aaaa)"),
    "Horas por jornada": ("Working hours per day", "Heures par jour"),
    "Escala del Gantt (1 = día, 7 = semana)": ("Gantt scale (1 = day, 7 = week)", "Échelle du Gantt (1 = jour, 7 = semaine)"),
    "Detalle de la figura": ("Chart detail", "Détail du graphique"),
    "Resumen": ("Summary", "Résumé"),
    "Completo": ("Complete", "Complet"),
    "Rend. (h/ud)": ("Performance (h/unit)", "Rendement (h/unité)"),
    "Equipos": ("Teams", "Équipes"),
    "Duración": ("Duration", "Durée"),
    "Dur. manual": ("Manual duration", "Durée manuelle"),
    "Toda la obra": ("Entire project", "Tout le chantier"),
    "Pred.": ("Pred.", "Préd."),
    "Desfase": ("Lag", "Décalage"),
    "Inicio": ("Start", "Début"),
    "Fin": ("Finish", "Fin"),
    "Actividad": ("Activity", "Activité"),
    "Añadir festivo": ("Add holiday", "Ajouter un jour férié"),
    "Eliminar festivo": ("Delete holiday", "Supprimer le jour férié"),
    "Aplicar parámetros y continuar  →": ("Apply parameters and continue  →", "Appliquer les paramètres et continuer  →"),
    "Secuenciar una tras otra": ("Sequence one after another", "Enchaîner les activités"),
    "Recalcular fechas": ("Recalculate dates", "Recalculer les dates"),
    "Dibujar plan de trabajo": ("Draw work plan", "Dessiner le planning des travaux"),
    "Doble clic sobre equipos, duración, continuidad, predecesora, tipo o desfase para editarlos.": (
        "Double-click teams, duration, continuity, predecessor, type or lag to edit.",
        "Double-cliquez sur les équipes, la durée, la continuité, le prédécesseur, le type ou le décalage pour modifier.",
    ),
    "Nº equipos": ("No. of teams", "Nº d'équipes"),
    "Duración manual": ("Manual duration", "Durée manuelle"),
    "Toda la obra (S/N)": ("Entire project (Y/N)", "Tout le chantier (O/N)"),
    "Predecesora (ID)": ("Predecessor (ID)", "Prédécesseur (ID)"),
    "Tipo (FC/CC/FF/CF)": ("Type (FC/CC/FF/CF)", "Type (FC/CC/FF/CF)"),
    "Desfase (días)": ("Lag (days)", "Décalage (jours)"),
    "Copiar plan seleccionado a su certificación": ("Copy selected plan to its certification", "Copier le planning sélectionné dans sa situation"),
    "Informe de desviaciones": ("Deviation report", "Rapport des écarts"),
    "Selecciona una cabecera «Plan» para copiar esa columna.": ("Select a “Plan” heading to copy that column.", "Sélectionnez un en-tête « Planning » pour copier cette colonne."),
    "Desviación y justificación": ("Deviation and justification", "Écart et justification"),
    "Selecciona una celda de certificación.": ("Select a certification cell.", "Sélectionnez une cellule de situation."),
    "Justificación:": ("Justification:", "Justification :"),
    "Plan": ("Plan", "Planning"),
    "Certificación": ("Certification", "Situation"),
    "TOTAL": ("TOTAL", "TOTAL"),
    "Plan de trabajo": ("Work plan", "Planning des travaux"),
    "No hay actividades que dibujar.": ("There are no activities to draw.", "Aucune activité à dessiner."),
    "Abrir PNG": ("Open PNG", "Ouvrir le PNG"),
    "Abrir PDF": ("Open PDF", "Ouvrir le PDF"),
    "Guardar como…": ("Save as…", "Enregistrer sous…"),
    "Cerrar": ("Close", "Fermer"),
    "Referencias": ("References", "Références"),
    "Marcar todas": ("Select all", "Tout cocher"),
    "Desmarcar todas": ("Clear all", "Tout décocher"),
    "Copiar plantillas…": ("Copy templates…", "Copier les modèles…"),
    "Guardar plan de trabajo": ("Save work plan", "Enregistrer le planning des travaux"),
}

_LANGUAGE = "es"
_PREFIXES = {
    "Proyecto: ": ("Project: ", "Projet : "),
    "Base de referencia: ": ("Reference database: ", "Base de référence : "),
    "Bases de referencia: ": ("Reference databases: ", "Bases de référence : "),
    "Total del presupuesto: ": ("Budget total: ", "Total du budget : "),
    "Informe guardado: ": ("Report saved: ", "Rapport enregistré : "),
    "Proyecto abierto: ": ("Project opened: ", "Projet ouvert : "),
    "BCCA cargado: ": ("BCCA loaded: ", "BCCA chargée : "),
    "Presupuesto cargado: ": ("Budget loaded: ", "Budget chargé : "),
    "Quitadas ": ("Removed ", "Retirées "),
    "Actividades: ": ("Activities: ", "Activités : "),
    "Plan de trabajo guardado en ": ("Work plan saved to ", "Planning enregistré dans "),
    "Figura generada en:\n": ("Chart generated at:\n", "Graphique généré dans :\n"),
    "Plan de trabajo generado: ": ("Work plan generated: ", "Planning généré : "),
    "No se pudieron leer las preferencias; se usará español:\n": (
        "Could not read preferences; Spanish will be used:\n",
        "Impossible de lire les préférences ; l'espagnol sera utilisé :\n",
    ),
    "No se pudo leer la configuración de informes:\n": (
        "Could not read report settings:\n",
        "Impossible de lire les paramètres des rapports :\n",
    ),
    "No se pudo guardar la configuración:\n": (
        "Could not save settings:\n",
        "Impossible d'enregistrer les paramètres :\n",
    ),
}
_REVERSE = {
    translated: source
    for source, translations in _TEXT.items()
    for translated in translations
}


def set_language(language: str) -> None:
    """Activa el idioma indicado, rechazando códigos no admitidos."""
    global _LANGUAGE
    if language not in LANGUAGES:
        raise ValueError(f"Idioma no admitido: {language}")
    _LANGUAGE = language


def get_language() -> str:
    """Devuelve el código del idioma activo."""
    return _LANGUAGE


def translate(
    text: str, language: str | None = None, *, source_language: str | None = None,
) -> str:
    """Traduce una etiqueta conocida desde o hacia cualquiera de los idiomas."""
    target = language or _LANGUAGE
    source = text if source_language == "es" else _REVERSE.get(text, text)
    activity_summary = re.fullmatch(
        r"Actividades: (\d+)  ·  Plazo: (\d+) días laborables", source
    ) or re.fullmatch(r"Activities: (\d+)  ·  Duration: (\d+) working days", source)
    if activity_summary is None:
        activity_summary = re.fullmatch(
            r"Activités : (\d+)  ·  Durée : (\d+) jours ouvrés", source
        )
    if activity_summary:
        count, duration = activity_summary.groups()
        if target == "es":
            return f"Actividades: {count}  ·  Plazo: {duration} días laborables"
        if target == "en":
            return f"Activities: {count}  ·  Duration: {duration} working days"
        if target == "fr":
            return f"Activités : {count}  ·  Durée : {duration} jours ouvrés"
    certification_column = (
        re.fullmatch(r"Certificación (\d+)", source)
        or re.fullmatch(r"Certification (\d+)", source)
        or re.fullmatch(r"Situation (\d+)", source)
    )
    if certification_column:
        number = certification_column.group(1)
        if target == "es":
            return f"Certificación {number}"
        if target == "en":
            return f"Certification {number}"
        if target == "fr":
            return f"Situation {number}"
    plan_column = re.fullmatch(r"(?:Plan|Planning) (.+)", source)
    if plan_column and target == "es":
        return f"Plan {plan_column.group(1)}"
    if plan_column and target != "es":
        return f"{'Plan' if target == 'en' else 'Planning'} {plan_column.group(1)}"
    for source_prefix, translations in _PREFIXES.items():
        if source.startswith(source_prefix):
            suffix = source[len(source_prefix):]
            if target == "es":
                return source
            return translations[0 if target == "en" else 1] + suffix
        for translated_prefix in translations:
            if text.startswith(translated_prefix):
                suffix = text[len(translated_prefix):]
                if target == "es":
                    return source_prefix + suffix
                return translations[0 if target == "en" else 1] + suffix
    if target == "es":
        return source
    translations = _TEXT.get(source)
    if translations is None:
        return text
    return translations[0 if target == "en" else 1]


# La localización de widgets Tk se retiró; la interfaz vigente usa PySide6.
