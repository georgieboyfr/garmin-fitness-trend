# Changelog

Format : [Keep a Changelog](https://keepachangelog.com/fr/1.1.0/), versionnement sémantique.

## [Non publié]

## [1.13.0] - 2027-01-02

Base en version 27 (photos retrouvées), mise à jour automatique au démarrage. À régler pour en profiter : le dossier de la photothèque dans `docker-compose.yml`, et `PHOTO_LIBRARY` dans le `.env` (README).

### Ajouté
- Photos Strava placées toutes seules sur la trace : l'archive ne garde ni leur heure ni leur position, elles sont retrouvées dans la photothèque d'origine (Synology Photos par exemple), montée en lecture seule. La date de chaque image est lue une fois ; seules celles prises autour d'une sortie à placer sont ouvertes et comparées. JPEG, HEIC, PNG et WebP.
- Placement rapide des autres : « Placer sur la carte », toucher la trace, photo suivante. Si la trace passe plusieurs fois au même endroit, le passage est demandé.
- Admin : lien direct vers la demande d'archive Strava.

## [1.12.0] - 2027-01-02

Base en version 26 (photos, sorties renommées), mise à jour automatique au démarrage.

### Ajouté
- Photos des sorties, tirées de l'archive complète de l'export Strava, y compris une archive déjà importée. Elles sont extraites en tâche de fond, réduites à 1 600 px dans `data/photos`, sans leurs données de prise de vue. Vidéos ignorées.
- Fiche d'une sortie : bloc « Photos », fermé par défaut ; aucune photo n'est chargée avant le premier clic. Visionneuse plein écran.
- Photos sur le tracé, sur la carte et dans le survol 3D (bouton appareil photo) : vignettes à leur place, et photo affichée au passage du coureur. La place vient de la position de la photo, sinon de son heure de prise de vue ; elle se choisit ou se corrige à la main.
- Admin : renommer les sorties dans Garmin Connect avec leur nom Strava. Liste à cocher, rien d'automatique, noms génériques exclus, anciens noms gardés pour y revenir.

## [1.11.2] - 2027-01-02

Base inchangée (version 25).

### Corrigé
- Survol 3D : la trace suit le relief affiché. Là où la carte dessine un relief plus grossier (au loin, ou pendant le chargement), elle flottait au-dessus des crêtes ou s'enfonçait dans la pente.
- Vue libre : largeur de la trace et marge au-dessus du sol calculées depuis la position réelle de la caméra.

## [1.11.1] - 2027-01-01

Base inchangée (version 25).

### Ajouté
- Survol 3D : D+ cumulé dans le bandeau du haut ; il finit sur le D+ de la fiche.

### Modifié
- Survol 3D : vitesse 2× par défaut.

## [1.11.0] - 2027-01-01

Base inchangée (version 25).

### Ajouté
- Survol 3D : relief fin de l'IGN en France, LiDAR HD et RGE ALTI là où il n'est pas encore publié, à la place de tuiles d'environ 30 m de résolution. Près de la trace, une altitude tous les 7 m environ (13 m sur un long parcours), et un maillage plus serré à l'écran : arêtes et barres rocheuses nettes sous le Plan IGN HD. Compter 5 à 15 Mo par survol.
- Ancien relief conservé hors de France, au loin, si l'IGN ne répond pas, avec l'économiseur de données et sans carte graphique. Sur un appareil trop lent, le maillage se desserre avant que l'image perde en netteté.

### Modifié
- Survol 3D : caméra de suivi presque trois fois plus loin par défaut, à la même distance de 0,5× à 2× ; sur une petite boucle, elle reste plus près que la vue d'ensemble.
- Couleur de la trace par défaut : la pente en trail et en randonnée, l'allure sur route.
- Sommets : un point haut sans nom n'est noté, avec arrêt, que s'il est le plus haut du parcours.
- Arrêt à un sommet plus court (1,8 s au lieu de 3,2 s), freinage bref au lieu de ramper sur les derniers mètres ; la fiche reste affichée un moment après la reprise.

### Corrigé
- Fin du survol : le parcours entier tient à l'écran en plein écran aussi (cadrage calculé jusque-là pour la petite carte), et la vue libre y revient également.

## [1.10.2] - 2027-01-01

Base inchangée (version 25).

### Corrigé
- Survol 3D : sur un versant, la caméra se place côté vallée et le montre de face, que le coureur monte, descende ou le longe. La 1.10.1 cherchait à rester derrière lui et se retrouvait en amont, versant de dos. Elle ne suit de derrière que sur le plat et les crêtes.
- Le tracé autour du coureur (ce qu'il vient de parcourir et la suite) compte autant que lui : la caméra évite qu'il passe derrière la montagne.
- En changeant de versant, la caméra commence à tourner avant la crête, même pour un demi-tour complet, et plus en douceur.

### Modifié
- La vue « Derrière » s'appelle « Suivi ».

## [1.10.1] - 2027-01-01

Base inchangée (version 25).

### Modifié
- Survol 3D : Plan IGN HD par défaut en France. Un autre fond déjà choisi sur l'appareil reste retenu.

### Corrigé
- Survol 3D, changement de versant (avec ou sans sommet) : la caméra tournait trop tard et filmait le coureur de côté ou de face. Il ralentit maintenant pendant qu'elle change de côté, et la vue de derrière l'emporte plus souvent sur la vue depuis l'aval. Dans les lacets courts, elle garde l'axe de la descente.
- Survol 3D, arrêt à un sommet : la caméra pivotait toujours du même côté puis revenait avant de repartir. L'arrêt fait partie du plan de vol : elle s'y tourne directement vers la suite.

## [1.10.0] - 2027-01-01

Migration de base : version 25 (une version plus ancienne ne peut plus lire la base, sauf à restaurer une sauvegarde).

### Ajouté
- Survol 3D : arrêt de quelques secondes à chaque sommet ou col, la caméra tourne un peu autour, avec le nom, l'altitude, le km, le temps et le D+ depuis le bas. Étiquettes posées sur le relief et repères sur le profil. Bouton « Sommets » pour s'en passer. Huit arrêts au plus, un seul par lieu.
- Noms des sommets : d'abord celui que tu as donné à la montée (page Performance), sinon OpenStreetMap, demandé une fois par an et par carré d'environ 10 km, jamais avec la trace ni la date. `SUMMITS=0` dans le `.env` pour ne rien envoyer : les altitudes restent.

- Deux nouveaux fonds, en 3D et sur la carte 2D : Plan IGN HD (arbres, bâtiments et ombres tirés du LiDAR, France) et OpenTopoMap (courbes de niveau, sentiers et noms, monde entier). En 3D, le Plan IGN classique remplace le Plan HD là où l'IGN ne l'a pas encore publié, et le dernier fond choisi est retenu. OpenTopoMap remplace OSM en France dans le survol ; OSM reste sur la carte 2D et hors de France.

### Corrigé
- Survol 3D : en basculant sur l'autre versant, le coureur pouvait rester caché derrière le relief le temps que la caméra pivote. Le plan de vol ne tolère plus que le relief passe devant lui : la caméra se place ou se redresse à l'avance. Sur téléphone, les chiffres tiennent dans un bandeau en haut de l'image, au lieu d'un panneau sous lequel il passait.

## [1.9.0] - 2026-12-27

Des données plus sûres, tes montées suivies dans le temps, et ce que la charge ne voyait pas. Migration de base : version 24 (une version plus ancienne ne peut plus lire la base, sauf à restaurer une sauvegarde). Toutes les sorties sont recalculées à la première synchro, sans rien redemander à Garmin ; la fitness peut bouger un peu là où une FC fausse est écartée.

### Ajouté
- Page Performance : « Tes montées ». Une montée faite au moins 3 fois est retrouvée même quand le reste de la boucle change : tous tes passages, record, tendance (temps et FC), nom de ton choix. La fiche d'une sortie donne le rang de chaque montée connue.
- FC aberrante écartée avant les calculs : pics impossibles, et capteur calé sur la cadence. La fiche de la sortie le dit, avec un bouton pour garder la FC d'origine.
- Admin, Physiologie : FC repos, FC max et LTHR peuvent valoir à partir d'une date ; les sorties d'avant gardent leurs valeurs, donc leur charge et leurs zones.
- Synchro Garmin en panne signalée par ntfy (une alerte, puis un rappel par semaine) et sur la page Coach.
- Cette semaine et bilan : tes efforts face aux cibles de la séance (nombre, allure ou FC), et la FC moyenne des footings face à l'endurance prévue. Un constat : le plan ne change pas.
- Page Forme : charge des descentes, D− par semaine et sa part raide, comparés à tes 8 semaines d'avant ; le coach prévient quand la semaine sort de l'ordinaire. Suivie à part : elle n'entre pas dans le HRSS.
- Découplage cardiaque sur les parcours vallonnés et en trail, d'après l'allure ajustée à la pente, si les deux moitiés ont un relief comparable.

### Corrigé
- Pendant une panne de synchro, le coach prenait les sorties manquantes pour des semaines sans course : bilan faux le dimanche, puis plan reconstruit. Il garde maintenant le plan de la dernière semaine connue ; bilan et prédictions attendent le retour de la synchro.

## [1.8.0] - 2026-12-26

Deux graphiques pour suivre tes progrès. Base inchangée (version 23), rien à recalculer.

### Ajouté
- Page Forme : « Ta FC à la même vitesse », une courbe par année et l'écart avec l'année précédente aux vitesses communes. La chaleur est retirée de la FC d'après l'effet mesuré sur tes propres sorties ; s'il n'est pas assez net, les sorties à 25 °C ou plus sont écartées.
- Page Courses : « Tes préparations comparées », la charge des 12 semaines avant chaque course confirmée, avec son résultat, et ta préparation en cours vers la prochaine.

### Modifié
- Page Forme : « Temps par zone de FC » passe dans l'affichage détaillé.

## [1.7.0] - 2026-12-25

Mieux utiliser ce que l'application sait déjà. Migration de base : version 23 (une version plus ancienne ne peut plus lire la base, sauf à restaurer une sauvegarde). Les métriques de toutes les sorties sont recalculées à la première synchro (sans rien redemander à Garmin).

### Ajouté
- Fiche d'une course : « Envoyer ce plan sur la montre ». Le parcours en étapes (montées, descentes, ravitos ; km ou blocs de 5 km sur route), chaque note avec le passage visé et l'allure, pour le temps choisi, sans alerte. Aux ravitos, le bouton Lap recale la montre.
- Fiche d'une course : ravitaillement entre deux ravitos (glucides, eau, eau par forte chaleur), avec tes propres quantités par heure, et la prévision météo dans les deux semaines avant un trail sur GPX.
- Cette semaine : météo de chaque séance à ton heure habituelle, et un créneau nettement plus favorable s'il y en a un parmi les heures où tu cours vraiment. Par forte chaleur, une séance dure se court à l'effort.
- Fiche d'une sortie : une phrase qui explique ta FC (chaleur, jours chargés, reprise, forme), ou qui dit que rien ne l'explique.
- Page Forme : tenue après 2 h (vitesse perdue sur tes sorties longues, par année) et foulée (cadence selon l'allure et la pente, en fin de sortie longue, par année).
- Plan du coach : « Peux-tu te fier au plan ? », la fitness annoncée 4 semaines avant face à celle atteinte.

### Modifié
- Affichage essentiel par défaut : les blocs d'analyse (Efficiency Factor, découplage, foulée, modèle de pente…) sont repliés. « Afficher le détail », en bas de page, les remet tous ; le choix est gardé dans le navigateur.

## [1.6.0] - 2026-12-25

Séances du coach sur la montre et météo des sorties. Migration de base : version 22 (séances envoyées, météo des sorties) ; une version plus ancienne ne peut plus lire la base, sauf à restaurer une sauvegarde.

### Ajouté
- Météo de chaque sortie en extérieur (température, humidité, vent) sur sa fiche, d'après Open-Meteo. L'historique se complète en arrière-plan, par petits lots. Le service ne reçoit que la position de départ arrondie à environ 10 km, l'altitude moyenne arrondie et le jour ; `WEATHER=0` dans le `.env` pour ne rien envoyer.
- Page Forme : effet de la chaleur sur ta FC, mesuré sur tes propres sorties, avec son intervalle. S'il est net, la fiche d'une sortie dit combien de battements il explique. Forme du jour, Efficiency Factor et estimateur ne sont pas modifiés.
- Coach, « Cette semaine » : bouton « Envoyer sur la montre » sur chaque séance à venir. Elle arrive dans le calendrier Garmin Connect avec ses étapes (échauffement, répétitions en temps ou en distance, récupérations, retour au calme), sans alerte d'allure ni de FC ; la cible est écrite dans la note de l'étape.
- Séance changée depuis l'envoi : « Mettre à jour sur la montre » remplace l'ancienne, sans doublon. « Retirer » l'enlève de Garmin. Tes autres entraînements Garmin ne sont jamais touchés.

## [1.5.1] - 2026-12-25

Correction du survol 3D. Pas de migration de base.

### Corrigé
- Survol 3D : pincer pour zoomer ou dézoomer pendant la lecture (ou choisir la vue « Libre ») figeait puis faisait planter l'onglet du navigateur. Le plan de vol était recalculé avec une caméra invalide, et la recherche des tuiles à précharger ne s'arrêtait plus.

## [1.5.0] - 2026-12-23

Le plan du coach suit ce que tu fais vraiment, et le dit ; contenu des séances revu d'après la littérature. Pas de migration de base.

### Ajouté
- Plan reconstruit tout seul après un décrochage : 2 semaines de suite sous la moitié de la charge qui entretient ta fitness (courses, affûtage et récupération mis à part). Une semaine de reprise en endurance (deux après 4 semaines d'arrêt ou plus, si la course en laisse le temps), puis des phases recalculées sur le temps qui reste.
- Plan à ton rythme réel : si 3 de tes 4 dernières semaines courues comptent moins de sorties que prévu, le plan passe à ton nombre de sorties (2 au moins), sur tes jours habituels. Les autres jours restent proposés en bonus et reviennent dans le plan après 2 semaines au-dessus de ce nombre.
- Le coach prévient : une ligne « Plan recalculé lundi » chaque semaine (séances faites, volume face au prévu), un encadré quand le plan est reconstruit, avec l'objectif à revoir s'il est trop ambitieux, et une phrase dans la notification du dimanche.

- Sorties longues à allure de course pour semi (un quart du temps) et marathon (un tiers), une semaine sur deux en phase spécifique.
- Trail d'au moins 5 h : week-ends enchaînés en phase spécifique (footing vallonné allongé la veille de la sortie longue).

### Modifié
- Progression des séances : un palier de plus toutes les 2 semaines de charge, et l'allure de course atteint ses plus longs blocs à la dernière séance (un 10 km de 12 semaines s'arrêtait à 6 × 1 km, il finit à 3 × 2 km).
- Seconde séance de la semaine complémentaire de la première (seuil si la première est vive, VMA ou côtes si elle est au seuil). Du semi à l'ultra, elle n'est ajoutée que si la semaine garde assez de footings.
- Sortie longue : au plus la moitié de la semaine (60 % en trail), 1,2 fois la durée de course pour un semi (entre 1 h 40 et 2 h 30), et −30 % une semaine avant la course.
- 30/30 : 12 à 18 répétitions au lieu de 10 à 12. Descente travaillée dès la phase de développement en trail.
- La séance clé va d'abord sur un jour assez long pour elle.
- Renforcement : conseils précisés (charges lourdes et sauts).
- « Le plan en un coup d'œil » montre d'abord le temps prévu, avec et sans plan ; « sans plan » prolonge ta semaine typique, plus la moyenne tirée par quelques grosses semaines ; à moins de 3 semaines de la course, un message remplace la comparaison.
- Semaine allégée seulement après 2 vraies semaines de charge ; sinon, elle devient une semaine de charge (préparation et maintien de forme).
- Une semaine de charge pas faite ne fait plus avancer la rotation des séances.

### Corrigé
- Une avance de fitness infime (moins d'un demi-point) bridait la semaine suivante, alors que le bilan disait « comme prévu ».
- Le bilan d'une semaine pouvait être figé avant l'analyse des sorties, avec une charge à 0 : il attend maintenant leur lecture, une semaine au plus.
- Séances à allure de course calées sur l'objectif même hors de portée : elles ne vont plus au-delà du mieux que l'estimateur donne avec la forme du moment, recalculé chaque lundi, et le plan le dit.
- Le temps prévu comptait encore une séance manquée depuis lundi, et une fitness déjà redescendue.
- L'info-bulle du plan annonçait une semaine d'affûtage sous 1 h 30 de course : c'est sous 2 h.

## [1.4.0] - 2026-12-23

Sauvegarde automatique, et suites de la revue du code : fiabilité de la synchro, rapidité, entretien. Pas de migration de base.

### Ajouté
- Sauvegarde quotidienne, après la synchro : la base en copie vérifiée, compressée et datée (7 dernières, puis une par semaine sur 5 semaines et une par mois sur 12 mois), et les fichiers d'origine (FIT, GPX, export Strava), copiés une fois et jamais effacés. Dossier réglé par `BACKUP_DIR`, à placer sur un autre volume ; sans lui, la base seule est copiée dans `data/backups` et l'admin le signale. État, liste des copies et sauvegarde immédiate dans l'admin ; un échec est signalé par ntfy s'il est configuré.
- Restauration en une commande (`python -m app.backup restore`), qui met de côté la base en place et remet en attente ce qui manque sur le disque (FIT à télécharger, sorties à relire).
- Synchro automatique en échec pour une cause passagère : nouveaux essais 30 min, 1 h, 2 h puis 4 h plus tard ; jamais après un refus de connexion ou trop de requêtes. Les prédictions de la semaine et le bilan attendent la fin des essais.

### Modifié
- Pages Courses (environ 1,3 s à 0,35 s) et Estimateur (environ 0,9 s à 0,3 s, une fois la première visite faite) plus rapides : comparaisons vectorisées, rejeu sur les courses passées gardé en mémoire tant que la base ne change pas.
- Pages et scripts compressés ; les fichiers appelés avec leur version restent un an dans le navigateur.
- Lecture des FIT : si le système tue un processus de lecture, les fichiers restants sont repris aussitôt avec un seul, au lieu d'attendre la synchro du lendemain.
- Entretien : moteur du coach découpé en modules (charge, calendrier, séances, saison, maintien, plan), modèles des pages Coach et Estimateur découpés par section. Plans et pages inchangés.

### Corrigé
- Une liste d'activités vide ou en partie illisible renvoyée par Garmin faisait marquer comme supprimées les sorties de la période : elles sont gardées, et le journal le dit.
- Suivre une course ou importer un GPX figeait toute l'application pendant le calcul.
- Une requête illisible sur l'objectif d'une échéance est refusée, au lieu de provoquer une erreur interne.

## [1.3.0] - 2026-12-23

Survol 3D refait : caméra, chargement des tuiles, trace. Pas de migration de base.

### Modifié
- Survol 3D, mise en scène refaite. La caméra suit un plan de vol calculé d'avance selon le relief : pour chaque seconde, le cap et l'inclinaison qui gardent le coureur et la suite du parcours visibles, le versant vu depuis l'aval, en tournant le moins possible ; elle prend de la hauteur quand le survol accélère. Départ et arrivée progressifs, vue d'ensemble cadrée au-dessus du panneau sous l'angle qui cache le moins de trace, puis rotation lente.
- Survol 3D, chargement : tuiles téléchargées avant l'ouverture puis 14 s d'avance sur le parcours, fond en basse résolution sous les photos nettes, survol ralenti si une tuile manque encore. La résolution baisse d'elle-même sur un appareil trop lent ; sans carte graphique, rendu allégé pour ne pas saturer la machine.
- Survol 3D, trace : dessinée en WebGL avec le coureur, dans la même image (halo, partie cachée par le relief estompée, points kilométriques) ; la suite du parcours et l'arrivée ne se dévoilent qu'au passage du coureur. En lecture, les réglages s'effacent après 3 s sans geste.
- MapLibre GL 4.7.1 remplacée par la 6.23.1 (WebGL 2 nécessaire).

### Corrigé
- Survol 3D : la ligne pouvait dépasser le rond du coureur ou s'arrêter avant lui.

## [1.2.0] - 2026-11-20

Première extension de la phase 5. Pas de migration de base.

### Ajouté
- Fiche de sortie : survol 3D du parcours (bouton « Survol 3D », ou onglet « 3D » de la carte). Relief (MapLibre GL, tuiles d'altitude Terrarium), photos aériennes IGN, Plan IGN ou OSM ; trace colorée selon l'allure, la FC, la pente ou l'altitude, dévoilée au fil du survol ; tableau de bord (distance, temps, allure, FC, altitude, pente) et profil cliquable pour se placer. Caméra derrière le coureur ou en drone, cap lissé côté serveur (lacets et demi-tours sans à-coups), inclinée vers la verticale quand un relief cache le coureur ; vue libre, plein écran, vitesse ×0,5 à ×8 (un 10 km dure 40 s). Bibliothèque chargée seulement à l'ouverture de la 3D ; résolution réduite sur téléphone et sans carte graphique.

## [1.1.0] - 2026-11-05

Estimateur et coach affinés après la v1.0.0. Au premier démarrage, la base passe en version 20 (tests de VMA). Dans l'admin, carte Physiologie, « Cibles du coach » : ressaisir la VMA testée avec la date du test.

### Modifié
- Coach, préparations 5 et 10 km : deux séances de qualité dès 4 jours en développement et en spécifique (une en foncier, en semaine allégée, la dernière semaine de charge et la semaine de course), sortie longue alors en endurance pure ; plus de spécifique ; sortie longue plafonnée (90 min pour 5 km, 100 min pour 10 km) et pas de seconde sortie longue optionnelle ; dernière semaine de charge allégée et footings courts la semaine de course, pour arriver frais.
- Coach : temps prévu à la fin du plan avec l'effet des séances spécifiques (1 à 3 % selon la durée du spécifique, repère de la littérature), affiché à part du temps « charge seule ».
- Estimateur : seules les courses confirmées et les VMA datées servent de référence (course de moins de 12 semaines, réglable, la plus proche de la distance visée ; sinon la VMA la plus récente ; les entraînements seulement à défaut) ; tests demi-Cooper détectés dans les sorties et à valider dans l'admin comme les courses (base en version 20).
- Estimateur : la VMA testée (datée dans l'admin) sert de référence pour toutes les distances, avec une extrapolation prudente (exposant de Riegel 1,08) ; sans effort à fond récent, le coach le signale et propose un test demi-Cooper dans le plan.
- Coach : temps proposé en fin de plan toujours recalculé (il reprenait celui du lundi, d'avant une nouvelle VMA).
- Coach : objectif proposé = temps prévu le jour de la course si le plan est suivi (et non plus avec la forme du jour, affichée à côté) ; verdict de ton objectif (trop ambitieux, réaliste, prudent) avec l'écart en % ; en semaine allégée, footing optionnel au lieu d'une seconde sortie longue.
- Coach : allure seuil jamais plus lente que 85 % de la VMA, pyramide à 92 % de la VMA ; footing optionnel d'une heure au plus.

## [1.0.0] - 2026-11-05

Phase 4 (coach) terminée, sur décision de Greg : le reste de l'étape 10 (durée ou distance au choix, séance de remplacement avec compatibilité, compatibilité dans le bilan) et le coach conversationnel (phase 4 bis) passent en phase 5 ; la validation sur 2 semaines réelles se fera en usage. Image `1.0.0` et `latest`. Pas de migration de base depuis la 1.0.0-alpha.

### Modifié
- Coach, retours de Greg sur le plan : sorties optionnelles toujours proposées et marquées (un jour « une semaine sur n » reste optionnel si une sortie de ce jour a été faite dans les semaines d'avant) ; séance reconnue à 1 jour près ; FC d'endurance en % de la FC de réserve (Karvonen) ou de la FC max, au choix dans l'admin (134 à 148 au lieu de « sous 160 » pour Greg) ; allure VMA selon la longueur de la fraction et VMA testée saisie dans l'admin ; toujours 10 min de retour au calme à la fin ; bloc soutenu au milieu des sorties longues vallonnées ; sorties longues sur le plat avec variations d'allure, et alternative sur le plat à la même charge pour une sortie vallonnée ; charge estimée de chaque séance, comparée à celle de la sortie faite ; renforcement de 15 à 20 min aux jours suggérés.
- Coach : séance idéale proposée en plus quand le temps du jour raccourcit la séance, au choix ; unité des cibles au choix (allure, FC, % FC max, % VMA, zone, sensation), l'effort sur 10 toujours affiché.
- Coach, contenu des phases d'après la littérature : séances du développement selon la course (VMA pour 5 et 10 km, seuil et tempo pour semi et marathon), allure de course en blocs qui s'allongent en phase spécifique (3 × 2 km à 3 × 5 km pour un semi, par exemple), pas de descente travaillée dans les 3 semaines avant un trail.
- Coach, écran : le programme du jour en tête de Cette semaine avec son rôle ; choix de l'autre proposition aussi dans le Plan ; plan en un coup d'œil repliable et mémorisé ; texte de démarrage en info-bulle ; cibles toujours dans le même ordre (allure, FC, effort et sensation), avec le % de la FC max et de la VMA en info-bulle.
- Coach et estimateur : allure et % VMA pour chaque intensité, en VAP en terrain vallonné ; colonne VAP dans les temps de passage d'une échéance et dans les tronçons de l'estimateur trail.
- Pages Forme et Sortie : zones de FC avec leurs FC et leur % de la FC max ; VMA testée affichée sur la page Forme.

## [1.0.0-alpha] - 2026-11-04

Pré-version de la phase 4 (coach) pour la tester sur le serveur avant la fin de la phase : étapes 1 à 9 bis faites, restent les unités au choix, la séance de remplacement, le bilan de semaine détaillé et la validation sur 2 semaines réelles. Image `1.0.0-alpha` seulement (pas `latest`). Au premier démarrage, la base passe en version 19 (calendrier du coach, bilans, temps prévus, choix des séances). Notification du dimanche : `NTFY_URL` et `NTFY_TOKEN` à ajouter au `.env`.

### Ajouté
- Coach, fiche de chaque échéance (demande de Greg) : le nom de la course mène à son temps prévu, à un lien vers l'estimateur et à ses temps de passage km par km (allure, passage, D+ et D− sur un GPX, ravitos), pour le temps prévu, l'objectif, la fourchette ou un temps saisi à la main.
- Coach, choix et variété des séances (phase 4, étape 9) : deux propositions par séance au même rôle (l'autre terrain pour une séance de qualité, une autre variante de sortie longue, footing plat ou vallonné), à choisir dans Cette semaine, le plan en tenant compte (base en version 19) ; bibliothèque de séances par famille avec tes allures (sous-onglet Séances) ; parcours habituels proposés pour les footings et sorties longues, le moins récemment couru d'abord ; indicateur de monotonie (Foster) de la semaine passée et prévue, comparé à tes semaines de l'année.
- Coach, orientation et semaines particulières (phase 4, étape 8) : orientation sans course au choix (maintien, reprise, foncier, vitesse, route longue, trail) qui change les séances, la sortie longue et la fitness visée ; avec une course, nuance au choix (plus de côtes, de vitesse ou d'endurance), signalée une fois si elle éloigne de l'objectif. Périodes particulières : Noël et douleur en plus, trois niveaux (pas de course à pied, minimum avec 1 ou 2 footings, normal allégé), pas de séance dure la veille, reprise allégée après une coupure, progression suspendue et séances faciles seulement en cas de maladie, blessure ou douleur (avec l'invitation à consulter) ; effet de chaque période à venir sur la fitness et le temps prévu de la course principale.
- Coach, maintien de forme sans course prévue (phase 4, étape 7) : plage de fitness à tenir tirée des 12 dernières semaines (médiane ± 10 %, pics de charge ramenés à la normale), 8 semaines avec le cycle 3 + 1, une séance de qualité qui varie, la sortie longue habituelle, le reste en endurance ; au-dessus de la plage, pas de semaine creuse ; sous la plage 2 semaines de suite, reprise progressive (charge au plus +10 % par semaine), creux de saison reconnu d'après l'an dernier ; récupération de la dernière course d'abord ; test facultatif (5 km ou montée connue) une semaine sur 8 ; « Envie de courir une course ? » avec les temps de l'estimateur et les distances cohérentes avec la forme. « Cette semaine », bilan du dimanche et notification marchent aussi sans course ; bascule automatique dès qu'une course est ajoutée.
- Coach, temps prévu le jour J (phase 4, étape 5) : chaque lundi, pour chaque échéance, l'estimateur avec la forme du dimanche soir est projeté sur la fitness que le plan donne avant la course (la plus haute des 2 semaines avant, l'affûtage gardant le niveau), avec ta relation personnelle entre fitness et niveau ; enregistré chaque semaine (semaines depuis l'ajout de la course rejouées, 12 au plus), affiché dans Cette semaine, le Plan et les Échéances (fourchette, fitness du moment et du jour J, temps avec la forme du moment), avec la courbe semaine après semaine face à l'objectif. Objectif à revoir seulement quand l'écart dure : 3 semaines de suite à plus de 3 %, proposition du dernier temps prévu, à prendre ou à garder (pas de nouvelle proposition avant 3 nouvelles semaines d'écart). Remplace le signal immédiat « objectif à revoir ». Base en version 18.
- Coach, bilan du dimanche et réajustement (phase 4, étape 4) : bilan de la semaine en tête de « Cette semaine » le dimanche (provisoire tant qu'une séance reste à faire), puis celui de la semaine dernière jusqu'au dimanche suivant ; verdict sans jugement, le plus bas de la part des séances faites et de la part de la charge réalisée (bien suivie dès 80 %, partiellement dès 50 %) ; séance clé, séances non faites (jamais rattrapées), séances déplacées, fitness réelle face à celle prévue, temps prévus des échéances au début et à la fin de la semaine. Deux questions, une réponse au clic : la semaine qui vient (chargée, normale, libre) et le ressenti (frais, normal, fatigué). Semaine suivante réajustée et expliquée : chargée, un tiers des séances en moins (séance clé et sortie longue gardées) ; libre, jours optionnels dans le plan sans hausse de la progression ; fatigue ressentie ou forme en zone de surcharge, semaine allégée (−30 %), progression décalée ; en avance sur le plan, charge gardée à ce que prévoyait le plan du lundi précédent. Bilan figé en base une fois la semaine close (base en version 17).
- Coach, « Cette semaine » allégé (remarques de Greg) : seules les courses de la semaine sont mises en avant, comme jour de course (priorité, date, compte à rebours, temps prévu, objectif, et le jour même la fraîcheur du matin en % de la fitness avec sa zone), et non plus comme « séance clé » ; jour de course marqué dans la semaine et dans le plan ; aperçu de la semaine prochaine (séances, minutes, charge, D+, courses, réajustement), qui suit le dimanche les réponses du bilan.
- Notification du bilan le dimanche soir par ntfy, une par semaine, après une synchro Garmin qui rapporte les sorties du jour : adresse du sujet et jeton dans le `.env` (`NTFY_URL`, `NTFY_TOKEN`), heure, activation et adresse publique du lien dans l'admin (section Notifications, avec un envoi d'essai).
- Coach, écran « Cette semaine » (phase 4, étape 3), sous-onglet par défaut : la semaine du plan calculée le lundi (stable au fil des sorties), séances faites détectées dans les sorties synchronisées (même jour d'abord, sinon déplacée à 2 jours au plus, rôle lu sur le temps par zone : facile, soutenue, séance dure, sortie longue, course confirmée), écarts notés sans jugement (plus courte, plus soutenue, faite un jour plus tard), séances non faites jamais rattrapées, sorties « en plus » ; séances, temps, charge et D+ faits face aux prévus ; séance clé et pourquoi ; ce qui peut sauter si le temps manque (optionnelles puis footings, jamais la séance clé, la sortie longue ni une course) ; prochaines courses avec compte à rebours, temps prévu et objectif. Le plan affiche la même semaine en cours.
- Coach, plan périodisé vers la course A (phase 4, étape 2) : de la semaine en cours à la course, affûtage selon la durée (1 ou 2 semaines), phases spécifique, développement et foncier, cycle 3 semaines de charge et 1 allégée (−30 %), fitness montée d'au plus +5 par semaine sans dépasser de 10 % le pic des 12 mois, bornée par les disponibilités (signalé quand elles limitent) ; séances par jour (sortie longue, une ou deux séances de qualité jamais à côté d'une autre séance dure, footings), durées tirées de la charge par heure du coureur, habitudes gardées à leur place (côtes sur un lieu vallonné), allures seuil, VMA et course, FC de l'endurance, D+ des sorties longues pour un trail ; séances de trail en montée à l'effort (pas d'allure course en min/km) ; fitness aujourd'hui, au plus haut avant l'affûtage et le jour J avec la fraîcheur en % de la fitness, simulées jour par jour. Page Coach en sous-onglets Plan, Échéances, Disponibilités et habitudes.
- Coach : bibliothèque de séances structurées (échauffement, répétitions, récupération explicite, retour au calme) avec une cible par étape (allure en plage, FC, effort perçu sur 10) et des paliers de progression ; durées rondes, footings d'au moins 30 min, distance approximative des footings sur route.
- Coach : variété des séances, qui tournent d'une semaine à l'autre (route et trail : fartlek, côtes courtes, sprints en côte, VMA en côte, montée continue au seuil, marche rapide en côte, descente travaillée, tempo ; sorties longues classique, progressive, vallonnée, avec descentes, spécifique ; footings vallonnés et lignes droites) ; D+ des sorties en endurance calé sur la vitesse de montée du coureur en endurance ; récupérations chiffrées dans les séances en côte.
- Coach : affûtage d'une semaine sous 2 h de course, jamais de semaine allégée avant 2 semaines de charge, sorties longues avec fin soutenue une semaine de charge sur deux, plafond de charge en 80/20 : le plan utilise tout le temps disponible.
- Coach : variété des séances clés, un tour complet du catalogue de la phase avant toute répétition (rotation sur les semaines de charge avec séance), catalogue élargi (VMA, pyramide, seuil, tempo aussi en trail), nouvelle séance pyramide.
- Coach, d'après la recherche : sortie la plus longue au plus +10 % sur celle des 30 derniers jours (Frandsen et al., 2025) ; affûtage qui garde la fréquence (footings raccourcis) ; consigne de renforcement chaque semaine (2 à 3 séances améliorent l'économie de course), avec de l'excentrique en trail.
- Coach : progression de la sortie longue (la plus longue des 4 semaines précédentes, réelles puis prévues, plus 10 % ou 10 min, le plus grand), sorties allongées dès le développement vers 90 % de la durée de la course ; séance de qualité aussi longue que les séances du coureur (durée médiane, dans le temps du jour) ; récupération chiffrée dans le rappel en côte et la montée continue.
- Coach : « Prêt pour le jour J », tes 8 dernières semaines face au plan et à ce que la course demande (sortie la plus longue, D+ par semaine, sorties longues, séances par mois, semaines régulières) ; « sans plan » = ta charge moyenne sur une période aussi longue que le plan (12 à 52 semaines), les pics de charge ramenés à la borne de Tukey (semaines au-delà de Q3 + 1,5 × l'écart interquartile de l'année précédente), courses gardées ; fitness et fraîcheur du jour J mises en avant ; lendemain d'une course B (ou C d'une heure et plus) au repos.
- Coach : périodes particulières (vacances, maladie, blessure, déplacement, semaine chargée) ajoutées ou supprimées dans les disponibilités, avec les séances prévues par semaine et leur durée maximale ; le plan suit ces jours, borne la charge et prévoit une semaine de reprise après une maladie ou une blessure.
- Coach : le plan reprend le mélange qui a fait monter la fitness du coureur, appris sur ses périodes de hausse (8 semaines, +5 de fitness au moins, hors courses, pics de charge ramenés à la borne) : charge que peut porter le temps disponible selon sa part de temps facile, soutenu et en séance, sorties soutenues (zone 3) dans la même proportion, séances prolongées d'un footing jusqu'au temps du jour ; repère « tes hausses passées » affiché face au plan. Sans assez d'historique, 80/20.
- Coach : fréquence d'un jour optionnel (chaque semaine, 1 sur 2, 1 sur 3, 1 sur 4, pré-remplie d'après l'historique) : ces semaines-là, le jour entre dans le plan et dans sa charge (sortie longue, sortie allongée de la phase spécifique) ; la montée de la charge suit la charge visée, pas le temps de chaque semaine.
- Coach : jours optionnels en bonus, hors du plan (sortie longue en endurance, ou la sortie allongée de la semaine, marquée « optionnelle », non comptée dans la charge) : le plan tient sur les jours « oui » ; en tête du plan, toutes les courses jusqu'à la course principale (priorité, date, compte à rebours, objectif ou estimation, rôle), semaines de course marquées.
- Coach, plusieurs courses (phase 4, étape 6) : le plan vise la prochaine course A, sinon la prochaine course, et place les autres à leur date : course B avec mini-affûtage (3 jours faciles, veille au repos), course C courue comme une grosse séance à la place de la séance clé ; récupération après chaque course selon la distance, le D+ et la priorité (un jour facile par 3 km d'effort, moitié pour une C), affichée et déduite de la charge ; conflits du calendrier signalés avec des solutions à choisir (passer en B ou en C, retirer) ; objectif signalé « à revoir » quand l'estimation du jour s'en écarte de plus de 3 %.
- Coach : deux réglages du plan posés au coureur (montée du volume de +10 ou +15 % par semaine ; sortie longue allongée une semaine spécifique sur deux, jusqu'à 90 % de la durée de la course, 3 h au plus, signalée « à caler ») ; D+ de chaque semaine affiché, D+ de la course visé en phase spécifique d'un trail avec tous les footings vallonnés ; rappel de la semaine de course 3 ou 4 jours avant plutôt que 2.
- Coach : le plan en un coup d'œil, face à « sans plan » (charge moyenne des 12 dernières semaines) : fraîcheur le jour J, régularité, travail spécifique, fitness, et graphique de la fitness et de la fraîcheur jour par jour.
- Coach (nouvel onglet, phase 4, étape 1) : calendrier des échéances séparé des courses suivies (date et priorité A, B ou C obligatoires, parcours GPX ou distance et D+, pré-remplissage depuis une course suivie), objectif proposé par l'estimateur (temps réaliste et fourchette avec la forme du jour) à accepter ou modifier ; disponibilités par jour (oui, optionnel ou non, durée maximale) et nombre maximal de séances par semaine et habitudes (lieu de passage récurrent d'un jour, quel que soit le tracé, sur 26 semaines, à nommer), facultatives et pré-remplies depuis l'historique. Au premier démarrage, la base passe en version 16 (calendrier du coach).

### Corrigé
- Coach : pages plus rapides, la détection des pics de charge est linéaire et mémorisée (7,4 s ramenées à 0,5 s pour l'effet des périodes).
- Coach : le plan est ancré à sa semaine de départ (ajout de la course principale, ou lendemain de la dernière course A) au lieu de repartir de la semaine en cours chaque lundi. Phases, cycle des semaines allégées, rotation et paliers des séances, alternances et fréquence des jours optionnels restent ainsi les mêmes d'une semaine sur l'autre ; seule la charge suit la forme réelle. Avant, une semaine allégée ne tombait jamais sur la semaine en cours, la séance clé de la semaine était toujours la première de la phase, et un jour optionnel « une semaine sur 3 » glissait sans jamais arriver.

## [0.4.0] - 2026-11-04

Compléments de l'estimateur et de la page Forme, après comparaison avec la thèse de L. Lerebourg sur la prédiction de la performance (2021). Au premier démarrage, les sorties sont recalculées (métriques en version 6 : nouvelle VAP).

### Ajouté
- Page Forme : VMA (meilleur effort route de 5 min), VO2max estimée (3,5 × VMA), FC au seuil (meilleure heure sur 12 mois, en % de la FC max) et allure au seuil (une heure d'après le niveau de l'estimateur).
- Indice de confiance de chaque estimation (route et GPX) : élevée, moyenne ou faible, avec ses raisons (extrapolation de distance, ancienneté et ajustement de la référence, précision mesurée sur les courses du terrain, durée au-delà de la plus longue sortie, pentes couvertes par le modèle allure-pente, exposant de fatigue par défaut).
- Précision de l'estimateur (page Estimateur) : limites à 95 % de Bland-Altman (biais ± 1,96 écart-type) et écart-type des écarts, pour la route, le trail et la vraie précision des courses suivies ; indicatives sous 10 courses.

### Modifié
- VAP selon la courbe de la GAP de Strava (calée sur la FC) au lieu de la formule de Minetti : en descente raide, l'effort remonte au lieu de baisser (facteur 0,88 à −9 %, 1,08 à −20 %, 1,50 à −30 %), la VAP des fortes descentes n'est plus plus lente que l'allure réelle. Métriques en version 6 (toutes les sorties sont recalculées : VAP, temps au km, forme du jour). Le modèle allure-pente de la page Estimateur est comparé à cette courbe ; l'équivalent plat du D+ de l'estimateur route reste celui de Minetti.

## [0.3.0] - 2026-11-03

Phase 3 (estimateur) : temps de course estimé sur route et sur un GPX de trail à partir de la forme actuelle, courses suivies semaine après semaine, précision mesurée sur les courses passées. Au premier démarrage, la base passe en version 15 (courses suivies) ; les sorties sont recalculées (métriques en version 5).

### Ajouté
- Métriques en version 5 (toutes les sorties sont recalculées) : temps en mouvement et distance par tranche de pente de 2 %.
- Page Estimateur (nouvel onglet) : forme actuelle sur les 12 dernières semaines (courbe allure-durée route et trail, VAM par palier, allure en descente par bande de pente, fitness et forme, Efficiency Factor comparé aux 12 mois précédents), calculée par une fonction pure versionnée rejouable à n'importe quelle date.
- Estimateur route : formule de Riegel à exposant personnel (calé sur la frontière des meilleurs efforts route des 2 dernières années), niveau tiré des meilleurs efforts route des 12 dernières semaines, fourchette optimiste / réaliste / prudent et allure cible ; saisie d'une distance et d'un D+ facultatif, tableau 5 km, 10 km, semi, marathon.
- Précision de l'estimateur route : rejeu sur chaque course route confirmée avec la forme de la veille, erreur moyenne, biais, part des résultats dans la fourchette, comparaison avec l'exposant personnel.
- Modèle allure-pente personnel (page Estimateur) : facteur de temps selon la pente, de −45 à +45 %, calé sur les sorties des 12 derniers mois (vitesse sur chaque pente rapportée à celle du plat de la même sortie), comparé à la formule de Minetti ; graphique et tableau avec l'allure et la vitesse verticale correspondantes.
- Page Estimateur : période de la forme actuelle (6, 8, 10 ou 12 semaines, aussi utilisée par l'estimateur route et sa validation) et période du modèle allure-pente (6 mois, 12 mois, 2 ans ou tout l'historique) réglables, choix mémorisés dans un cookie.
- Estimateur trail sur GPX (page Estimateur) : import d'un GPX (gardé dans `data/gpx`, derniers parcours rappelés), distance équivalente plat selon le modèle allure-pente personnel, temps total (Riegel jusqu'à 2 h, puis exposant de fatigue calé sur la courbe allure-durée longue), fourchette, profil avec les temps de passage, tronçons homogènes par pente (plat, douce, moyenne, forte, vallonné : découpage optimal du profil en pentes régulières) avec D+ et D−, temps, allure et passage. Altitude du MNT (IGN, Copernicus hors de France) interrogé une fois par parcours et mis en cache, celle du GPX à défaut ; D+ et D− filtrés avec les réglages de l'admin (le D+ brut d'un GPX bruité était surestimé de 10 %).
- Ravitaillements sur le parcours d'un GPX (page Estimateur) : proposés d'après les points nommés du GPX, modifiables et enregistrés avec le parcours (km, nom, durée d'arrêt) ; passage estimé à chaque ravito avec sa fourchette, temps, D+ et D− depuis le point précédent, arrêt et départ ; arrêts ajoutés au temps final ; repères sur le profil.
- Estimation trail en temps total : arrêts saisis aux ravitos, sinon part d'arrêt calée sur tes courses trail passées (croît avec le carré de la durée), répartie dans les temps de passage.
- Précision de l'estimateur trail : rejeu sur chaque course trail confirmée, sa propre trace servant de GPX, avec la forme de la veille ; erreur moyenne et biais face au temps total, part des résultats dans la fourchette, arrêts réels et estimés, écart en mouvement pour diagnostic.
- Sous chaque estimation (route et GPX) : tes 3 courses confirmées les plus proches en distance et en D+ (temps réel, fitness du jour), et l'effet de la forme (temps estimé avec 5 ou 10 points de fitness de plus ou de moins le jour J, d'après la relation entre ton niveau et ta fitness sur ton historique).
- Courses suivies, indépendantes du coach (page Estimateur et une page par course) : parcours GPX ou distance avec D+, date et objectif facultatifs ; prédiction enregistrée chaque lundi par le planificateur (forme du dimanche soir), 12 semaines rejouées à l'ajout ; vue d'ensemble avec l'évolution sur 4 semaines ; graphique par course avec la fourchette et l'objectif. Migration `0014_tracked_races`.
- Après la course : course suivie reliée automatiquement à sa sortie (ou à la main), résultat face à la dernière prédiction (écart, fourchette, objectif), point du résultat sur le graphique. Migration `0015_tracked_link_manual`.
- Calibration de l'estimateur (admin) : correction proposée par terrain d'après le rejeu des courses confirmées, appliquée sur demande et figée, signalée sur les estimations.
- Fiche d'une course réalisée : estimation rejouée sur sa trace avec la forme de la veille et celle d'aujourd'hui, face au temps réel, et courbe de l'écart cumulé le long du parcours sur le profil d'altitude, ou au choix temps de passage réels et estimés.
- Précision de l'estimateur : erreur sur les courses ayant servi au réglage (flatteuse) séparée de la vraie précision (prédictions enregistrées avant le départ des courses suivies, rejeu des courses suivantes).

### Modifié
- Estimateur : chaque référence route est ramenée à ton aérobie du jour d'après l'évolution de ta vitesse à FC égale (85 % de la LTHR, droite FC / vitesse sur 12 mois), et cherchée sur 4 mois au lieu de 12 semaines ; référence affichée avec son ajustement. Semaines rejouées des courses suivies recalculées quand l'estimateur change. Valeurs par défaut génériques (part d'arrêt, effet de la forme).
- Page Estimateur : biais affiché « sans biais » au lieu de « −0,0 % ».
- Estimateur route : exposant standard de Riegel (1,06) au lieu de l'exposant personnel, qui se trompait davantage sur les courses passées (8,4 % d'erreur moyenne contre 4,4 %) ; l'exposant personnel reste affiché pour comparaison.

### Corrigé
- Menu des pages responsive : sur petit écran, un bouton ouvre la liste des pages (elle défilait hors de l'écran) ; blocs dépliés de la page Performance et formulaires des courses suivies tenus dans la largeur du téléphone.
- En développement, scripts et styles rechargés à chaque démarrage (le navigateur gardait d'anciennes versions).

## [0.2.0] - 2026-11-03

Phase 2 (statistiques) : pages Accueil, Volume et régularité, Sorties, Performance, Forme et Courses, fiche de chaque sortie, détection des courses. Au premier démarrage, toutes les sorties sont recalculées (métriques en version 4).

### Ajouté
- Pages de statistiques (templates Jinja, ECharts embarqué, thèmes clair/sombre/automatique, menu compact sur mobile, info-bulles), protégées par la session de l'admin : page d'accueil avec le cumul de l'année face à l'an dernier à la même date (distance, D+, km-effort, sorties), la courbe de distance cumulée, la dernière sortie et les totaux.
- Métriques de chaque sortie, recalculées si la version de l'algorithme ou les paramètres du `.env` changent : temps en mouvement, TRIMP et HRSS, temps par zone de FC (Friel, sur la LTHR), meilleures FC moyennes sur 20, 30 et 60 min, terrain (route, trail au-delà de 20 m de D+ par km, indoor).
- Admin : carte « Physiologie » avec la LTHR estimée (meilleure FC moyenne tenue une heure sur 12 mois) à côté de la valeur réglée, et la FC max observée.
- Page Volume et régularité : filtre route / trail, semaines actives, série en cours et plus longue série de semaines consécutives, D+ par km ; cumul jour par jour de toutes les années (distance, D+ ou km-effort) ; totaux, km-effort et D+ par km par année ; distance ou D+ par mois ; calendrier en heatmap par année.
- Page Sorties : liste paginée (25 par page) avec nom, description Strava, terrain, distance, D+, temps en mouvement, allure, FC moyenne et charge ; recherche dans le nom et la description, filtres par année et terrain, tri par colonne ; une carte par sortie sur mobile.
- Page Performance : records en fenêtre glissante sur 1, 3, 5, 10 km, semi et marathon (route et trail séparés, top 10, filtre par année, pics GPS filtrés), meilleur temps par année, courbe allure-durée par année (1 min à 2 h), VAM sur les montées de plus de 200 m (meilleure par année, top 10).
- Admin : LTHR, FC max et FC repos modifiables (bouton « Utiliser l'estimation », retour aux valeurs du `.env`), avec recalcul automatique des sorties.
- Page Forme : fitness, fatigue et forme (Banister, sur la charge HRSS) avec la zone de forme et la montée sur 7 jours, pic de fitness par année, temps par zone de FC par année (repère 80/20), Efficiency Factor des sorties faciles et plates (médiane mensuelle), découplage cardiaque des sorties de plus d'une heure sur le plat (repère 5 %).
- Parcours similaires : les sorties qui suivent le même tracé (même départ, distance à ±5 %, écart de forme sous 40 m, même sens) sont regroupées ; dans la liste des sorties, écart (temps en mouvement) à la moyenne des autres passages et rang.
- Fiche de chaque sortie (`/sorties/<id>`), accessible depuis toutes les pages : résumé (temps en mouvement et écoulé, allure, FC, charge, EF, découplage), tracé sur fond Plan IGN, photos aériennes ou OpenStreetMap, profils d'altitude, d'allure et de FC synchronisés avec la carte, temps par kilomètre, zones de FC, meilleurs efforts, passages sur le même parcours.
- Liste des sorties : temps écoulé en plus du temps en mouvement.
- Page Forme : repères historiques pour situer fitness, fatigue et forme (jauge entre le minimum et le maximum de l'historique, plage habituelle des 12 derniers mois, rang, valeur il y a un an, record) ; droites de tendance de l'Efficiency Factor (12 derniers mois et depuis le début, en % par an).
- Détection des courses : score combinant nom ou description (mots-clés modifiables), effort cardiaque pour la durée, charge par heure, distance ronde, allure inhabituelle, top 3 sur un segment, départ loin de chez soi, week-end en matinée, absence d'arrêts ; courses probables à confirmer ou rejeter dans l'admin, ou depuis la fiche d'une sortie.
- Page Courses : courses confirmées avec la forme le jour J et une semaine avant, l'allure comparée aux sorties habituelles, et un graphique forme / performance.
- Records et tops 10 : aperçu de la description.
- Accueil : écart avec l'an dernier seulement s'il est notable, projection de fin d'année, record annuel, sorties par semaine.
- Fiche de sortie : intervalles de la séance (tours de la montre si séance structurée ou tours manuels, sinon blocs d'effort détectés sur l'allure, route seulement), résumé « N × durée à allure », efforts surlignés sur le profil d'allure.
- Fiche de sortie : classement de chaque meilleur effort dans l'année et sur toute la période (même terrain ; VAM route et trail confondus).
- Liste des sorties : curseurs de distance et de D+ (minimum et maximum, bornés par l'historique), nombre de sorties par page au choix (25, 50, 100 ou 200, 50 par défaut, mémorisé), position (« 51–100 sur 659 ») et navigation en haut et en bas de la liste, ligne entière cliquable, jour de la semaine dans la date.
- Fiche de sortie : bloc « Efficiency Factor » et « Découplage cardiaque » expliqués (unité, médiane de l'EF des 12 mois précédents sur le même terrain, lecture du découplage, conditions de calcul) ; zoom de la carte avec Ctrl + molette ou au pincement du pavé tactile ; charge par heure.
- Page Performance : FC moyenne de chaque record (et de chaque montée) ; top 10 dépliés présentés en tableau (rang, temps, allure, FC, date, sortie et description) ; meilleurs temps par année cliquables (ouvrent la sortie) et années cliquables (tops 10 de l'année) ; meilleures montées par palier de 100, 200, 500 et 1 000 m de D+ (top 10), aussi classées sur la fiche de sortie. Métriques en version 4 : recalcul automatique de toutes les sorties.
- Page Forme : jauges et chiffres colorés selon l'état (vert favorable, jaune à surveiller, rouge défavorable), zones colorées sur la jauge de forme, position par rapport à la plage habituelle ; périmètre du découplage indiqué (route plate, au moins une heure).
- Page Courses : info-bulle sur « Vs habituel » et allure habituelle au survol.
- Cumuls jour par jour (Accueil, Volume) : repère « aujourd'hui » et bouton qui affiche toutes les années à la date du jour.
- VAP (allure ajustée à la pente, formule de Minetti) des sorties trail, sur la fiche, dans la liste des sorties et dans le tableau par kilomètre.
- Fiche de sortie : « Forme du jour », la FC de la sortie face à celle attendue à sa vitesse ajustée à la pente, d'après les minutes stables des 90 jours précédents (fractionné et dénivelé pris en compte).

### Modifié
- Liste des sorties : colonne « vs parcours » retirée (l'écart au parcours reste sur la fiche de la sortie) ; temps en mouvement et temps écoulé réunis dans une colonne « Temps » (l'écoulé n'apparaît que s'il diffère d'au moins une minute) ; FC et charge en retrait, description sur une ligne.
- Fiche de sortie : bloc « Ce parcours » déplacé en bas de la fiche ; dernier kilomètre incomplet affiché par sa seule distance (« 682 m »).
- Hors de France, le D+ de Strava remplace celui du MNT Copernicus (qui compte les bâtiments) quand l'activité est appariée.
- Le terrain d'une sortie est recalculé quand son D+ change.
- Le cookie de session couvre tout le site (et plus seulement `/admin`) ; après connexion, retour à la page demandée.

### Corrigé
- Fiche de sortie : le découplage n'est plus affiché sur les sorties vallonnées ou trail (comme sur la page Forme), et il est signalé comme non pertinent sur une séance fractionnée.
- Carte : icône du choix des fonds de carte, absente faute des images de Leaflet.
- VAM : le temps des montées était lu sur la distance nettoyée des pics GPS alors que le profil d'altitude suit la distance brute ; après un pic, des VAM invraisemblables apparaissaient (plus de 9 000 m/h). Les sauts d'altitude de plus de 1 m/s sont aussi ignorés.

## [0.1.1] - 2026-11-03

### Corrigé
- La racine du site (`/`) renvoyait « Not Found » : elle redirige vers l'admin en attendant les pages de statistiques (phase 2).

## [0.1.0] - 2026-11-03

Phase 1 (socle) : nouvelle application qui remplace l'ancien backend.

### Ajouté
- Brief de refonte, décisions de la phase 0, `CLAUDE.md`.
- Nouveau squelette `app/` : configuration par variables d'environnement, base SQLite avec migrations numérotées appliquées au démarrage, table des montres (Forerunner 35, 245, 255), point de santé `/health`.
- Admin protégée (`/admin`) : identifiant et mot de passe hashé argon2 dans `.env`, session en cookie HttpOnly signé (Secure derrière HTTPS), 5 essais par quart d'heure, protection CSRF.
- Connexion Garmin depuis l'admin, reprise de `wmts-gpx-heatmap` : code MFA saisi dans l'admin, choix de mémoriser ou non le mot de passe, `garminconnect` 0.3.20.
- Synchro Garmin : liste des activités mois par mois (premier import complet depuis une date réglable, puis incrémental depuis la dernière activité moins 30 jours), renommages et suppressions détectés, FIT originaux stockés dans `fit/<id>.fit` sans jamais être retéléchargés, FIT existants repris, pauses entre les appels.
- Synchro quotidienne dans le conteneur (heure réglable, rattrapage après un redémarrage), lancement manuel et réimport complet depuis l'admin, progression et historique des synchros.
- Lecture des FIT (fitdecode) après chaque synchro : modèle de montre et séries de points (temps, distance, position, altitude, FC, vitesse, cadence) dans `series/<id>.parquet`, version du lecteur enregistrée, lecture répartie sur plusieurs processus.
- D+ / D− recalculés : altimètre pour les montres à baromètre (Forerunner 255), sinon MNT le long de la trace GPS (IGN RGE ALTI en France, Copernicus GLO-30 ailleurs, profil mis en cache), D+ = 0 sans GPS. Rééchantillonnage tous les 10 m, filtre médian (3 points), seuil d'hystérésis par source (baromètre 1 m, MNT 3,5 m) ; version de l'algorithme et réglages enregistrés avec chaque résultat. Calibré pour coller au D+ de la montre à baromètre (0,4 % du D+ Garmin) et MNT recalé sur le baromètre (0,2 % au total).
- Admin : carte « Dénivelé » (D+ par source comparé à Garmin, réglages, recalcul sans appel à Garmin).
- Import de l'export Strava (zip complet ou `activities.csv` seul, en français ou en anglais) depuis le dossier surveillé `strava/` ou l'admin : noms et descriptions donnés dans Strava (les noms génériques sont ignorés), appariés aux activités Garmin par heure de départ ; sorties de course sans montre importées depuis leur trace (GPX ou FIT) ; seul l'export le plus récent compte.
- Admin : carte « Noms Strava » (envoi du fichier, noms repris, sorties sans activité Garmin, fichiers traités).
- Nouvelle base `trend.db` (l'ancienne `fitness.db` n'est pas touchée).
- Tests unitaires (pytest) et lint (ruff).
- CI GitHub Actions (lint et tests à chaque push) ; image Docker amd64 et arm64 publiée sur ghcr.io à chaque tag `v*`.
- `docker-compose.yml` utilise l'image publiée, conteneur sous l'utilisateur du NAS (`PUID` / `PGID`).

### Supprimé
- Ancienne application (`backend/`, page unique Chart.js, `generate_token.py`) : remplacée par `app/`.
- Dockerfile multi-étapes, utilisateur non root, healthcheck, version injectée au build.
