"""Versioned, localized welcome text for the public guide."""

ATHENA_WELCOME_ID = "athena-welcome-v1"
ATHENA_WELCOME_MESSAGES = {
    "es": (
        "Hola, soy Atenea, diosa de la sabiduría y tu guía. ¡Te doy la bienvenida a Odyssey! Cuéntame con naturalidad qué quieres recordar: Odyssey organiza tus notas, conecta lo relacionado y te ayuda a recuperar el conocimiento cuando lo necesites. Tú decides y mantienes el control.",
        "En Hades (notas) puedes explorar y editar lo guardado; Cronos ordena el tiempo; Iris ayuda a visualizar la información; y Forja permite personalizar tipos y propiedades. La demostración siguiente es ficticia.",
        "Ejemplo ficticio: «Hoy he comido con Carlos. Su hija Lucía empieza la universidad en septiembre». Hades podría mostrar notas conectadas de Carlos y Lucía. La mención se conserva como la cuentes; este ejemplo no guarda datos.",
        "Iris · ejemplo ficticio: actividades relacionadas a lo largo de tres meses. Los datos del gráfico son inventados para mostrar una visualización; no describen tu cuenta ni se han consultado tus notas.",
        "Puedes responderme directamente, preguntarme cómo funciona Odyssey o proponer una mejora. Empezamos cuando quieras; puedes revisar lo guardado y decidir cada cambio.",
    ),
    "ca": (
        "Hola, soc l’Atena, deessa de la saviesa i la teva guia. Et dono la benvinguda a Odyssey! Explica amb naturalitat què vols recordar: Odyssey organitza les notes, connecta allò relacionat i t’ajuda a recuperar coneixement. Tu decideixes i mantens el control.",
        "A Hades (notes) pots explorar i editar el que has desat; Cronos ordena el temps; Iris ajuda a visualitzar la informació, i Forja permet personalitzar tipus i propietats. L’exemple següent és fictici.",
        "Exemple fictici: «Avui he dinat amb en Carles. La seva filla Llúcia comença la universitat al setembre». Hades podria mostrar notes connectades de Carles i Llúcia. Aquest exemple no desa dades.",
        "Iris · exemple fictici: activitats relacionades durant tres mesos. Les dades del gràfic són inventades; no descriuen el teu compte ni hem consultat les teves notes.",
        "Em pots respondre directament, preguntar com funciona Odyssey o proposar una millora. Quan vulguis, comencem; pots revisar el que s’ha desat i decidir cada canvi.",
    ),
    "fr": (
        "Bonjour, je suis Athéna, déesse de la sagesse et votre guide. Bienvenue dans Odyssey ! Racontez naturellement ce que vous souhaitez retenir : Odyssey organise vos notes, relie les informations associées et vous aide à retrouver vos connaissances. Vous gardez le contrôle.",
        "Dans Hadès (notes), vous pouvez explorer et modifier vos contenus ; Cronos organise le temps ; Iris aide à visualiser les informations ; Forge personnalise les types et propriétés. L’exemple suivant est fictif.",
        "Exemple fictif : « Aujourd’hui, j’ai déjeuné avec Carlos. Sa fille Lucía commence l’université en septembre. » Hadès pourrait afficher des notes liées sur Carlos et Lucía. Aucune donnée n’est enregistrée ici.",
        "Iris · exemple fictif : activités associées sur trois mois. Les données du graphique sont inventées ; elles ne décrivent pas votre compte et aucune de vos notes n’a été consultée.",
        "Vous pouvez me répondre directement, me demander comment fonctionne Odyssey ou proposer une amélioration. À vous de choisir ce qui est conservé et chaque modification.",
    ),
    "en": (
        "Hello, I’m Athena, goddess of wisdom and your guide. Welcome to Odyssey! Tell Odyssey naturally what you want to remember: it organizes notes, connects related information, and helps you find knowledge later. You stay in control.",
        "In Hades (notes), explore and edit what is saved; Cronos organizes time; Iris helps visualize information; and Forge customizes types and properties. The example below is fictional.",
        "Fictional example: “Today I had lunch with Carlos. His daughter Lucía starts university in September.” Hades could show connected notes about Carlos and Lucía. This example saves no data.",
        "Iris · fictional example: related activities across three months. The chart data is invented; it does not describe your account, and no notes were queried.",
        "Reply to me directly, ask how Odyssey works, or suggest an improvement. You decide what to keep and whether to make each change.",
    ),
}

# Original automatic messages remain identifiable for a non-destructive upgrade.
ATHENA_WELCOME_LEGACY_MESSAGES = {
    "es": (
        "Hola, soy Atenea. Puedes contarle a Odyssey lo que quieras recordar y encontrarlo después sin "
        "elegir carpetas ni notas.",
        "Notes te ayuda a revisar lo guardado; Hades muestra cómo quedó una operación. Tú mantienes el "
        "control de cada cambio.",
        "Ejemplo ficticio: «Hoy he comido con Carlos. Su hija Lucía empieza la universidad en septiembre». "
        "Odyssey podría conectar las menciones; esta demostración no crea ni guarda ninguna nota.",
        "Puedes preguntarme cómo funciona Odyssey, contarme un problema o proponer una mejora. Si quieres, "
        "empezamos con una nota real tuya.",
    ),
    "ca": (
        "Hola, soc l’Atenea. Pots explicar a Odyssey què vols recordar i trobar-ho més endavant sense "
        "triar carpetes ni notes.",
        "Notes t’ajuda a revisar el que has desat; Hades mostra com ha quedat una operació. Tu mantens el "
        "control de cada canvi.",
        "Exemple fictici: «Avui he dinat amb en Carles. La seva filla Llúcia comença la universitat al "
        "setembre». Odyssey podria connectar les mencions; aquesta demostració no crea ni desa cap nota.",
        "Em pots preguntar com funciona Odyssey, explicar-me un problema o proposar una millora. Si vols, "
        "podem començar amb una nota teva.",
    ),
    "fr": (
        "Bonjour, je suis Athéna. Vous pouvez raconter à Odyssey ce que vous souhaitez retenir et le "
        "retrouver ensuite sans choisir de dossier ni de note.",
        "Notes vous aide à consulter ce qui est enregistré ; Hadès montre le résultat d’une opération. "
        "Vous gardez le contrôle de chaque changement.",
        "Exemple fictif : « Aujourd’hui, j’ai déjeuné avec Carlos. Sa fille Lucía commence l’université en "
        "septembre. » Odyssey pourrait relier ces mentions ; cette démonstration ne crée ni n’enregistre "
        "aucune note.",
        "Vous pouvez me demander comment fonctionne Odyssey, me signaler un problème ou proposer une "
        "amélioration. Si vous voulez, commençons avec une vraie note à vous.",
    ),
    "en": (
        "Hello, I’m Athena. Tell Odyssey what you want to remember and find it later without choosing "
        "folders or notes.",
        "Notes helps you review what is saved; Hades shows the result of an operation. You stay in control "
        "of every change.",
        "Fictional example: “Today I had lunch with Carlos. His daughter Lucía starts university in "
        "September.” Odyssey could connect those mentions; this demo creates and saves no notes.",
        "Ask me how Odyssey works, report a problem, or suggest an improvement. If you like, we can start "
        "with one of your real notes.",
    ),
}
