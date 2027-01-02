# Garmin Fitness Trend

Statistiques de course à pied auto-hébergées, à partir des activités Garmin Connect : volume,
records, forme, courses, la fiche détaillée de chaque sortie, et un estimateur de temps de
course sur route ou sur le GPX d'un trail.

Une seule image Docker, légère (Python, SQLite, pas de base de données à installer), publiée
pour amd64 et arm64 : elle tourne sur à peu près tout, d'un NAS à un Raspberry Pi ou un vieux
PC. Les données restent chez soi, dans un dossier `data`.

Course à pied uniquement (route, trail, tapis) : les autres sports sont ignorés.

![Accueil : l'année en cours face aux précédentes, jour par jour](docs/screenshots/accueil.png)

## Fonctionnalités

**Données**

- Synchro Garmin quotidienne : métadonnées et fichiers FIT originaux, téléchargés une seule
  fois. Le FIT est la source de vérité, tout le reste en est recalculé.
- D+ recalculé : altimètre pour les montres à baromètre, sinon modèle numérique de terrain le
  long de la trace (IGN RGE ALTI en France, Copernicus ailleurs).
- Photos des sorties, tirées de l'archive Strava : affichées au clic sur la fiche, sur la carte et le
  long du survol 3D.
- Sorties renommées dans Garmin Connect avec leur nom Strava, à la demande depuis l'admin.
- Noms et descriptions repris de l'export de compte Strava (pas d'API) ; les sorties faites
  sans montre Garmin sont importées depuis l'archive.
- Métriques versionnées, recalculées automatiquement quand l'algorithme ou les réglages
  changent : temps en mouvement, charge (TRIMP, HRSS), zones de FC sur la LTHR, Efficiency
  Factor, découplage cardiaque, meilleurs efforts en fenêtre glissante, VAM, VAP (allure
  ajustée à la pente, selon la courbe de la GAP de Strava calée sur la FC).

- FC aberrante écartée avant les calculs (pics, capteur calé sur la cadence), FC d'origine
  rétablie en un clic ; FC max, FC repos et LTHR datées (v1.9).
- Météo de chaque sortie (température, humidité, vent), d'après [Open-Meteo](https://open-meteo.com/)
  (CC BY 4.0, usage non commercial) : seuls la position arrondie à environ 10 km, l'altitude moyenne
  arrondie et le jour sont envoyés ; `WEATHER=0` dans le `.env` pour s'en passer.

**Pages** (protégées par la connexion de l'admin, ordinateur et mobile, thème clair ou sombre,
affichage essentiel ou détaillé)

- **Accueil** : l'année en cours face à l'an dernier à la même date, projection de fin
  d'année, dernière sortie.
- **Volume et régularité** : cumuls jour par jour de chaque année (distance, D+, km-effort),
  totaux annuels et mensuels, calendrier, semaines actives et séries.
- **Sorties** : liste filtrable (année, terrain, texte, plages de distance et de D+), triable,
  en cartes sur mobile.
- **Fiche de sortie** : carte (Plan IGN, Plan IGN HD, photos aériennes, OpenTopoMap ou OpenStreetMap), profils
  d'altitude, d'allure et de FC, temps et VAP par kilomètre, intervalles (tours de la montre
  ou détection automatique), zones de FC, meilleurs efforts et leur classement, comparaison
  avec les autres passages sur le même parcours, et **forme du jour** : la FC de la sortie
  face à celle attendue à cette vitesse ajustée à la pente. Pour une course, l'estimateur
  rejoué sur sa propre trace (forme de la veille et d'aujourd'hui) face au temps réel, en
  écart cumulé ou en temps de passage le long du parcours. **Survol 3D** du parcours sur le
  relief (photos aériennes IGN, Plan IGN HD ou classique, OpenTopoMap) : trace colorée selon l'allure, la FC, la
  pente ou l'altitude, dévoilée au fil du survol, D+ cumulé, caméra dont l'angle est choisi d'avance selon
  le relief (coureur toujours visible, sans à-coups dans les lacets), tuiles préchargées,
  profil cliquable, plein écran ; court arrêt aux sommets et aux cols avec leur nom et leur altitude, versant vu de face,
  couleur par défaut selon la pente en trail et l'allure sur route, vue du parcours entier à la fin (v1.11).
  Noms : ceux de tes montées, sinon © contributeurs OpenStreetMap (ODbL), demandés par carrés d'environ
  10 km à l'API Overpass ; `SUMMITS=0` dans le `.env` pour s'en passer.
- **Performance** : records route et trail sur 1 km à marathon (top 10, par année), courbe
  allure-durée, VAM, meilleures montées par palier de D+, et tes montées récurrentes, suivies
  même quand le reste de la boucle change (v1.9).
- **Forme** : VMA, VO2max estimée, FC au seuil (en % de la FC max) et allure au seuil ;
  fitness, fatigue et forme (modèle de Banister) situées dans l'historique, temps par zone de
  FC, Efficiency Factor et découplage cardiaque, effet de la chaleur sur la FC,
  tenue après 2 h, foulée (cadence),
  FC à la même vitesse, année par année (v1.8), charge des descentes (v1.9).
- **Courses** : détection automatique des courses, validation en un clic, forme le jour J,
  12 semaines de préparation de chaque course comparées à celle en cours (v1.8).
- **Estimateur** : temps de course « si je courais maintenant », avec une fourchette et un
  indice de confiance (élevée, moyenne, faible) qui en donne les raisons.
  - Route : formule de Riegel depuis une référence ramenée à ta forme du jour par l'évolution
    de ta vitesse à FC égale : une course récente (12 semaines, réglable), la plus proche de la
    distance visée ; sinon ta VMA la plus récente (saisie dans l'admin ou test demi-Cooper
    détecté et confirmé) ; les entraînements seulement à défaut, avec un test proposé.
  - Trail sur un GPX importé : altitude du MNT, distance équivalente plat selon ton modèle
    allure-pente personnel, fatigue au-delà de 2 h tirée de tes sorties longues, arrêts
    habituels en course ou saisis aux ravitaillements ; tronçons (montée, descente,
    vallonné…), temps de passage et profil.
  - Tes courses passées les plus proches, effet de la forme (plus ou moins de fitness le
    jour J), précision rejouée sur tes courses passées : erreur moyenne, biais et limites à
    95 % (l'écart dans lequel finissent 95 % des courses).
  - **Courses suivies** : prédiction enregistrée chaque semaine, courbe avec fourchette et
    objectif, puis résultat une fois la course courue et reliée à sa sortie.
- **Coach** (v1.0.0, règles explicites, sans LLM) :
  - Échéances A, B ou C avec objectif proposé par l'estimateur, fiche de chaque course
    (temps prévu, temps de passage km par km) ; disponibilités et habitudes déduites de
    l'historique, modifiables.
  - Plan périodisé vers la course A (foncier, développement, spécifique, affûtage), cycle
    3 + 1, hausse de fitness plafonnée, séances structurées avec tes allures et ta FC, deux
    propositions par séance, bibliothèque de séances, parcours habituels variés, monotonie.
  - Plusieurs courses (mini-affûtage en B, séance en C, récupération, conflits signalés) ;
    maintien de forme sans course ; orientation au choix et périodes particulières
    (vacances, maladie, blessure, douleur…).
  - **Cette semaine** : séances faites détectées dans les sorties, bilan du dimanche et
    réajustement de la semaine suivante, notification ntfy ; temps prévu le jour J avec la
    fitness projetée, objectif à revoir si l'écart dure 3 semaines ; programme du jour en
    tête, avec son rôle.
  - **Séances sur la montre** (v1.6) : un bouton envoie la séance dans le calendrier Garmin Connect,
    étape par étape, sans alerte d'allure ni de FC ; elle se met à jour ou se retire de la même façon.
  - **Plan de course sur la montre** (v1.7) : le parcours en étapes avec les passages visés, ravitos
    compris, et le ravitaillement à emporter d'après tes propres quantités par heure.
  - Séance faite face à ses cibles (v1.9) : nombre d'efforts, allure ou FC. Synchro Garmin en panne :
    alerte ntfy, plan gardé et bilan en attente.
  - Météo de chaque séance à ton heure habituelle, créneau plus favorable proposé (v1.7) ; fiabilité
    du plan : fitness annoncée 4 semaines avant face à celle atteinte.
  - Plan qui suit ce que tu fais (v1.5) : après 2 semaines peu courues, il se reconstruit seul
    (reprise en endurance, puis phases recalculées) et te prévient ; il s'adapte au nombre de
    sorties que tu tiens vraiment ; semaine allégée seulement après de vraies semaines de
    charge.
  - Séances qui progressent jusqu'à la course : allure de course en blocs de plus en plus
    longs, sorties longues à allure semi ou marathon, week-ends enchaînés pour les trails de
    5 h et plus, descente travaillée tôt ; temps prévu avec et sans plan.
  - Séances : cibles d'intensité au choix (allure, FC, % FC max, % VMA, zone, sensation,
    toujours avec l'effort sur 10), allure en VAP en terrain vallonné, charge estimée face à
    la charge faite, toujours 10 min de retour au calme ; séance idéale proposée quand le
    temps du jour la raccourcit ; sorties optionnelles toujours proposées ; renforcement aux
    jours suggérés. Séances selon la course (VMA pour 5 et 10 km, seuil pour semi et
    marathon, allure de course en blocs qui s'allongent ; pas de descente travaillée dans
    les 3 semaines avant un trail). FC d'endurance (Karvonen ou % FC max) et VMA testée
    réglables dans l'admin.

| Fiche de sortie | Sorties |
| --- | --- |
| ![Fiche d'une sortie : chiffres clés, VAP, forme du jour, Efficiency Factor](docs/screenshots/sortie.png) | ![Liste des sorties filtrée par terrain et distance](docs/screenshots/sorties.png) |
| **Performance** | **Forme** (thème sombre) |
| ![Records route en fenêtre glissante, top 10 avec la FC](docs/screenshots/performance.png) | ![Fitness, fatigue et forme situées dans l'historique](docs/screenshots/forme.png) |

Les noms des sorties sont masqués sur ces captures.

**Admin** : connexion Garmin (MFA compris), synchro manuelle et journal, import Strava,
réglages du D+, LTHR et FC (avec une estimation tirée des sorties), courses probables,
calibration de l'estimateur (correction proposée d'après les courses passées, appliquée sur
demande), sauvegarde quotidienne et son état.

## Installation

Il faut Docker et Docker Compose.

1. **Dossier** : créer un dossier, y copier [`docker-compose.yml`](docker-compose.yml) et
   [`.env.example`](.env.example) renommé en `.env`.

2. **`.env`** : renseigner `HR_MAX`, `HR_REST`, `LTHR`, `SEX`, `TZ`, et `PUID` / `PGID`
   (utilisateur propriétaire du dossier `data`, donné par la commande `id`). Le conteneur ne
   tourne pas en root.

3. **Mot de passe de l'admin** :

   ```bash
   docker compose run --rm garmin-fitness-trend python -m app.auth
   ```

   Copier la ligne `ADMIN_PASSWORD_HASH='…'` affichée dans `.env`, en gardant les guillemets
   simples (le hash contient des `$`).

4. **Démarrer** :

   ```bash
   docker compose up -d
   ```

   L'application écoute sur le port 9193. Pour y accéder depuis l'extérieur, la placer
   derrière un reverse proxy en HTTPS.

5. **Connecter Garmin** : ouvrir `/admin`, se connecter, puis renseigner les identifiants
   Garmin (code MFA saisi dans l'admin si Garmin le demande). Au choix : ne pas mémoriser le
   mot de passe (recommandé, seul le jeton de session est gardé) ou le mémoriser sur le
   serveur. Lancer ensuite le premier import.

   Le premier import télécharge tout l'historique, lit les FIT et calcule l'altitude des
   sorties sans baromètre : de quelques minutes à une demi-heure selon l'historique et la
   machine, une seule fois. Ensuite, la synchro quotidienne ne traite que les nouvelles
   sorties.

## Sauvegarde et restauration

Chaque jour, après la synchro, l'application sauvegarde ce qui ne se reconstruit pas : la base
(réglages, coach, courses, prédictions), en copie vérifiée et datée, et les fichiers d'origine
(FIT, GPX, export Strava). Les 7 dernières copies de la base sont gardées, puis une par semaine
sur 5 semaines et une par mois sur 12 mois. L'état s'affiche dans l'admin ; un échec est
signalé par ntfy, s'il est configuré.

**À régler une fois** : sans réglage, seule la base est copiée, dans `data/backups`, sur le même
disque que les données. Pour survivre à une panne de disque :

1. créer un dossier sur un **autre volume** (ou un disque USB, un partage réseau), accessible en
   écriture à l'utilisateur `PUID` / `PGID` ;
2. dans `docker-compose.yml`, décommenter la ligne `- /volume2/…:/backup` et y mettre ce dossier ;
3. dans `.env`, mettre `BACKUP_DIR=/backup`, puis `docker compose up -d` ;
4. dans l'admin, « Sauvegarder maintenant », et vérifier que l'avertissement a disparu.

**Restaurer**, application arrêtée :

```bash
docker compose stop
docker compose run --rm garmin-fitness-trend python -m app.backup list
docker compose run --rm garmin-fitness-trend python -m app.backup restore            # la dernière
docker compose run --rm garmin-fitness-trend python -m app.backup restore 2026-12-20 # ou un jour
docker compose up -d
```

La base en place est mise de côté dans `data`, jamais effacée. Les séries et les altitudes, non
sauvegardées, se recalculent à la synchro suivante. Le compte Garmin est à reconnecter si `data`
a été perdu : les jetons sont des secrets, ils ne sont pas copiés. Garder aussi une copie du
fichier `.env`.

## Photos d'origine (Synology Photos)

Facultatif. L'archive Strava ne garde ni l'heure ni la position des photos. L'application peut les
retrouver dans ta photothèque, en lecture seule, et placer les photos sur la trace :

1. dans `docker-compose.yml`, décommenter la ligne `- /volume1/homes/…:/photos:ro` et y mettre ton dossier
   (File Station, Propriétés, « Emplacement ») ; les sous-dossiers par année et par mois sont parcourus ;
2. dans `.env`, mettre `PHOTO_LIBRARY=/photos` ; l'utilisateur `PUID` / `PGID` doit pouvoir lire ce dossier ;
3. `docker compose up -d`, puis suivre l'avancement dans l'admin, « Noms et photos Strava ».

La date de chaque image est lue une fois (les jours de sortie d'abord), puis le dossier est relu chaque
jour. Seules les images prises autour d'une sortie à placer sont ouvertes. Rien n'y est écrit.

## Export Strava

Facultatif, pour les noms, les descriptions et les photos. Demander l'export de compte sur strava.com
(Paramètres > Mon compte > Télécharger ou supprimer votre compte), puis déposer dans
`data/strava/` (ou envoyer depuis l'admin) :

- l'archive `.zip` complète, au moins une fois : elle contient les traces des sorties faites
  sans montre Garmin, qui sont alors importées ;
- ensuite, le seul fichier `activities.csv` extrait de l'archive suffit.

Seul l'export le plus récent compte ; un fichier déjà traité n'est pas relu.

## Feuille de route

| Phase | Contenu | État |
| --- | --- | --- |
| 1. Socle | Synchro Garmin, lecture des FIT, D+, import Strava, admin, image Docker | Terminée (v0.1) |
| 2. Statistiques | Pages Volume, Sorties, Performance, Forme, Courses ; fiche de sortie ; détection des courses | Terminée (v0.2) |
| 3. Estimateur | Temps de course estimé depuis un GPX ou une distance et la forme actuelle (route : Riegel, références ajustées par la FC ; trail : modèle allure-pente personnel par tronçon, fatigue, arrêts), validé sur les courses passées, courses suivies semaine après semaine | Terminée (v0.3, compléments en v0.4 : confiance, limites à 95 %, repères de la page Forme) |
| 4. Coach | Plan d'entraînement adaptatif autour des courses prévues (ou maintien de forme), séances détectées, bilan du dimanche, réajustement | Terminée (v1.0) |
| 5. Extensions | Survol 3D des sorties (v1.2, refait en v1.3, zoom à deux doigts corrigé en v1.5.1, arrêts aux sommets en v1.10, relief LiDAR HD en v1.11, photos des sorties en v1.12, placées d'après la photothèque en v1.13), sauvegarde automatique (v1.4), plan du coach qui suit ce qui est fait (v1.5), envoi des séances vers la montre (v1.6), séance de remplacement avec compatibilité, météo des sorties (v1.6), plan de course sur la montre, créneaux météo, explication des sorties, endurance et foulée (v1.7), FC à la même vitesse et préparations comparées (v1.8), montées récurrentes, FC nettoyée, descentes et séances face à leurs cibles (v1.9), coach conversationnel (LLM), sommeil et VFC, carte de toutes les traces, suivi des chaussures… | En cours |

Le détail et les décisions prises sont dans le cahier des charges,
[`Stats running — idées pertinentes.md`](Stats%20running%20—%20idées%20pertinentes.md) ;
l'historique des versions dans [`CHANGELOG.md`](CHANGELOG.md).

## Développement

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements-dev.txt   # .venv/bin/python sous Linux
.venv/Scripts/python -m pytest -q
.venv/Scripts/python -m ruff check app tests
DATA_DIR=./data-dev .venv/Scripts/python -m uvicorn app.main:app --port 8765
```

FastAPI, templates Jinja, ECharts, Leaflet et MapLibre GL embarqués (pas d'étape de build), SQLite et
Parquet. La CI (GitHub Actions) lance le lint et les tests à chaque push ; un tag `vX.Y.Z`
construit l'image pour amd64 et arm64 et la publie sur
`ghcr.io/georgieboyfr/garmin-fitness-trend`.

## Limites connues

- L'application ne peut pas savoir si le dossier de sauvegarde est vraiment sur un autre disque :
  elle signale seulement qu'il est dans `data`. Sur un NAS, deux dossiers partagés du même volume
  partagent le même sort.
- Si toutes les sorties d'un mois sont vraiment supprimées dans Garmin, elles restent affichées
  ici : une liste vide ne se distingue pas d'une panne.
- L'API Garmin Connect utilisée (`garminconnect`) n'est pas officielle : elle peut changer.
  Les appels sont espacés, les FIT sont conservés en local et les erreurs sont visibles dans
  l'admin.
- Le service d'altitude IGN demande une connexion Internet au moment du calcul ; en cas de
  coupure, le D+ est simplement reporté à la synchro suivante.
- L'estimateur se cale sur les données de chaque coureur (pentes, fatigue, arrêts, relation
  FC / vitesse), mais ses réglages ont été choisis sur un petit nombre de courses d'un seul
  coureur : l'erreur affichée sur ces courses est flatteuse. La page sépare la vraie
  précision, mesurée sur les prédictions enregistrées avant le départ des courses suivies.
  Avec peu de courses dans l'historique, elle n'est pas mesurable au début.
- La VAP et le modèle allure-pente ignorent la technicité du terrain.
- Une estimation tirée d'une VMA (test de 6 min) a une fourchette large, surtout sur semi et
  marathon : une vraie course la resserre. L'effet des séances spécifiques sur le temps prévu
  en fin de plan (1 à 3 %) est un repère de la littérature, pas une mesure sur tes données.
- Les repères de la page Forme sont des estimations de terrain : la VMA vient du meilleur
  effort de 5 min sur route et reste sous-estimée sans effort de 5 min couru à fond
  récemment (la VO2max en découle) ; la FC au seuil est la meilleure heure de course, qui
  peut être gonflée par la chaleur ou la dérive cardiaque.
- Les repères du coach (hausse de charge, affûtage, récupération, détection des séances
  faites) viennent de la littérature et des choix de Greg ; ils n'ont pas encore été validés
  sur un plan suivi plusieurs semaines en réel.
- Le coach dit si une séance a atteint ses cibles, mais n'en tient pas compte dans le plan ; il se
  réajuste le lundi, pas en cours de semaine. Sans séance programmée sur la montre, les efforts de
  moins de 40 s et les séances de 1 ou 2 blocs ne se comparent pas.
- FC aberrante : règles réglées sur des sorties simulées, pas encore sur de vraies erreurs de capteur.
  Dans le doute, la FC est gardée : une FC calée sur la cadence du début à la fin n'est pas détectée.
- Montées récurrentes : au moins 100 m de D+. Un arrêt en route compte dans le temps.
- Descentes : D− compté en mètres, sans la technicité du terrain ni conversion en charge.
- Le coach ne remplace pas une séance par une autre saisie à la main, et il ne parle pas
  (pas de LLM) : ce sont des extensions prévues.
- Météo : valeurs de modèles à l'ombre, pour un lieu arrondi, pas une mesure sur place. L'effet de la
  chaleur est une tendance statistique : fatigue, humidité et soleil n'en sont pas séparés.
- Plan de course : la montre mesure rarement la distance exacte du parcours ; les étapes se décalent
  un peu, sauf aux ravitos où le bouton Lap les recale.
- Créneaux météo : un seul lieu, celui d'où partent le plus de tes sorties des 60 derniers jours.
- Tenue après 2 h : la pente est prise en compte, pas la technicité du terrain.
- Séances sur la montre : l'envoi passe par l'API non officielle de Garmin Connect ; seules les séances
  de la semaine en cours s'envoient, une par une. Celles déjà faites restent dans ta bibliothèque
  Garmin tant que tu ne les y supprimes pas.
- Photos : il faut l'archive complète de l'export Strava. Elle ne garde ni l'heure ni la position des photos :
  sans la photothèque d'origine, elles se placent à la main. Une photo recadrée ou retouchée avant l'envoi sur
  Strava n'est pas toujours reconnue. Une heure sans fuseau est lue dans celui de l'application (`TZ`).
- Sommets du survol : points hauts nommés d'au moins 40 m de relief, sommets et cols nommés à moins de 60 m,
  et le point le plus haut du parcours même sans nom. Les noms arrivent quelques minutes après la mise à jour, et manquent si OpenStreetMap n'en a pas.
- Survol 3D : il faut une connexion Internet (tuiles IGN, OpenTopoMap, OSM) et une carte graphique pour qu'il
  soit fluide (WebGL 2 ; rendu allégé sinon). Relief LiDAR HD ou RGE ALTI de l'IGN en France, 5 à 15 Mo
  par survol ; ailleurs, tuiles AWS Terrarium d'environ 30 m de résolution : crêtes fines adoucies.
- Un seul utilisateur.
