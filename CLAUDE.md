# CLAUDE.md

Statistiques de course à pied à partir des données Garmin, hébergées en Docker sur un Synology.

## Référence

Le cahier des charges est [`Stats running — idées pertinentes.md`](Stats%20running%20—%20idées%20pertinentes.md). Il fait foi : toute décision qui le contredit y est reportée (section 10) avant d'être codée. Section 7 = idées à ne pas implémenter sans demande explicite.

## Conventions

- Une phase à la fois (section 8 du brief), terminée, testée et taguée avant la suivante.
- Conventional Commits, petites étapes, versionnement sémantique, `CHANGELOG.md` à jour.
- À chaque version poussée (tag `vX.Y.Z`), `README.md` mis à jour et poussé aussi : fonctionnalités, feuille de route, limites (demande de Greg du 3 novembre 2026).
- Tests unitaires pour chaque calcul (D+, records, charge, détection des courses, estimations).
- Course à pied uniquement (`running`, `trail_running`, tapis) dans les statistiques et la charge.
- Le FIT brut est la source de vérité ; chaque étape est idempotente ; les calculs sont versionnés.
- Le LLM ne calcule jamais rien ; aucun nom ni description issus de Strava ne lui est envoyé (table `strava_activities`, vue `activity_names`).
- Secrets uniquement dans `.env` (jamais commité), données dans `/data` (jamais commité).
- En cas d'ambiguïté, poser la question à Greg plutôt que supposer.
- « Terminé » = tests verts, image Docker construite, visible sur ordinateur et mobile, CHANGELOG à jour.
- Fin de chaque étape, avant de proposer de couper : serveur de test lancé sur les données locales et onglet Chrome ouvert pour Greg sur la page concernée (voir Commandes), demande de Greg du 4 novembre 2026.
- Sessions courtes : une étape par session. Étape terminée = commit, suivi ci-dessous à jour, puis proposer à Greg de couper la session et lui donner la phrase de reprise : « Lis CLAUDE.md et reprends à la prochaine étape non cochée de la phase en cours. »
- Toute idée de Greg non implémentée est notée, datée, dans la section 7 du brief (« Idées notées en cours de route »).
- Les calculs s'adaptent aux données de chaque coureur et évoluent avec elles : pas de constante calée sur les données de Greg, tout doit marcher pour quelqu'un d'autre (principe de Greg du 4 novembre 2026, section 10 du brief).

## État d'avancement

- [x] Phase 0 — Audit et plan validés (2 novembre 2026, voir section 10 du brief)
- [x] Phase 1 — Socle (v0.1.1, en production sur le Synology le 3 novembre 2026)
  - [x] 1. Squelette : `app/`, migrations, tests, Dockerfile
  - [x] 2. Connexion Garmin depuis l'admin (`garminconnect` 0.3.20), admin protégée minimale
  - [x] 3. Synchro : reprise des FIT existants, métadonnées, incrémental
  - [x] 4. Parsing FIT vers Parquet, modèle de montre
  - [x] 5. D+ altimètre ou MNT (calibration croisée MNT/baromètre, voir section 10 du brief)
  - [x] 6. Noms et descriptions Strava, sorties sans montre importées
  - [x] 7. CI GitHub, image amd64/arm64 sur ghcr (v0.1.0 publiée le 3 novembre 2026)
  - [x] Bascule du Synology et vérification de l'admin
- [x] Phase 2 — Statistiques (v0.2.0, en production sur le Synology le 3 novembre 2026)
  - [x] 1. Socle de l'interface : templates Jinja, navigation, thèmes clair/sombre, ECharts, accès protégé, page d'accueil
  - [x] 2. Métriques par activité versionnées : temps en mouvement, TRIMP/HRSS, zones FC (LTHR), route ou trail, estimation de la LTHR
  - [x] 3. Page Volume et régularité
  - [x] 4. Page Sorties : liste paginée
  - [x] 5. Records en fenêtre glissante, courbe allure-durée, VAM : page Performance
  - [x] 6. Page Forme : Fitness/Fatigue/Form, Efficiency Factor, découplage, temps par zone
  - [x] 7. Parcours similaires et comparaison des temps, fiche de chaque sortie (carte, profils, temps au km)
  - [x] 8. Détection des courses, validation dans l'admin, page Courses
  - [x] 8 bis. Fiche de sortie : intervalles (tours de la montre ou détection sur l'allure), classement des meilleurs efforts (3 novembre 2026)
  - [x] 8 ter. Modifications notées par Greg (liste du 3 novembre 2026)
    - [x] a. Liste des sorties : sans « vs parcours », curseurs min–max de distance et de D+ (bornes de l'historique), nombre de sorties par page au choix (50 par défaut, mémorisé), pagination en haut et en bas avec la position, lisibilité
    - [x] b. Fiche de sortie : bloc « vs parcours » en bas, dernier km affiché « (682 m) », EF et découplage expliqués, zoom de la carte à la molette
    - [x] c. Performance : records dépliés réorganisés avec la FC moyenne, meilleurs temps par année cliquables (sortie) et année cliquable (top 10 de l'année), top 10 des montées sur 100, 200, 500 m, 1 km de D+
    - [x] d. Forme, Courses, Volume : couleur des jauges selon l'état, périmètre du découplage indiqué (sorties plates d'au moins 1 h), info-bulle « vs habituel », bouton « aujourd'hui » sur les cumuls
    - [x] e. VAP (allure ajustée à la pente, min/km) sur les sorties trail (formule de Minetti, choix de Greg)
    - [x] f. Indicateur de forme du jour sur la fiche de sortie : vitesse et FC face à l'attendu, en tenant compte des intervalles et du dénivelé (FC attendue à la vitesse, choix de Greg)
  - [x] 9. Vérification ordinateur et mobile, v0.2.0 (tag, CHANGELOG, image construite par la CI, mise à jour du Synology)
    - [x] Commit et tag `v0.2.0` (3 novembre 2026), pages vérifiées en local sur ordinateur et en largeur mobile
    - [x] Push du tag, image construite par la CI, mise à jour du Synology et vérification sur le téléphone (3 novembre 2026)
- [x] Phase 3 — Estimateur (v0.3.0, 3 novembre 2026 ; section 5 du brief ; erreur moyenne mesurée sur les courses passées affichée)
  - [x] 1. Forme actuelle : profil calculé sur les 6 à 12 dernières semaines (courbe allure-durée récente, VAM, allure en descente, fitness, EF), fonction pure versionnée, visible sur une page Estimateur minimale (3 novembre 2026)
  - [x] 2. Route : Riegel à exposant personnel calé sur les meilleurs efforts récents, fourchette optimiste / réaliste / prudent, allure cible ; saisie d'une distance (et D+ éventuel), « si je courais maintenant » (3 novembre 2026 ; choix à valider par Greg, section 10 du brief)
  - [x] 3. Validation route : estimateur rejoué sur les courses confirmées avec la forme de la veille, erreur moyenne affichée (3 novembre 2026 : exposant standard 1,06 retenu par Greg, 4,4 % d'erreur sur 3 courses, estimation encore trop lente, biais non corrigé)
  - [x] 4. Modèle allure-pente personnel (allure selon la pente à effort égal, montée et descente), calé sur les sorties ; comparé à la VAP de Minetti (3 novembre 2026 ; choix à valider par Greg, section 10 du brief)
  - [x] 5. Trail sur GPX : import du GPX, découpage en tronçons homogènes, temps par tronçon (modèle allure-pente et facteur de fatigue tiré de la courbe allure-durée), profil et temps de passage (3 novembre 2026 ; choix à valider par Greg, section 10 du brief)
  - [x] 6. Ravitaillements saisis sur un GPX (proposés d'après ses waypoints), arrêts comptés dans les temps de passage (3 novembre 2026 ; trail sans GPX abandonné et barrières horaires reportées par Greg, choix à valider, section 10 du brief)
  - [x] 7. Validation trail : rejeu sur les courses trail passées (leur propre trace sert de GPX), erreur moyenne affichée (3 novembre 2026 : temps total visé, arrêts tirés des courses passées, choix de Greg ; 5,3 % d'erreur sur 5 courses, modèle sur 12 mois ; choix à valider, section 10 du brief)
  - [x] 8. Comparaison avec les courses passées les plus proches (distance, D+) et effet de la forme (temps estimé avec plus ou moins de fitness le jour J) (3 novembre 2026 : −0,81 % de temps par point de fitness sur l'historique ; choix à valider, section 10 du brief)
  - [x] 9. Courses suivies, indépendantes du coach : liste (GPX ou distance, date facultative), prédiction enregistrée chaque semaine, graphique par course avec fourchette et objectif, vue d'ensemble sur 4 semaines (3 novembre 2026 ; enregistrement le lundi et 12 semaines rejouées à l'ajout, choix de Greg ; reste à valider, section 10 du brief)
  - [x] 10. Après la course : activité reliée automatiquement, écart prédiction / résultat, calibration (3 novembre 2026 ; correction proposée et activée dans l'admin, choix de Greg ; reste à valider, section 10 du brief)
  - [x] 10 bis. Fiche d'une course réalisée : bouton qui lance l'estimation sur la trace de la sortie (forme de la veille et forme d'aujourd'hui), graphique de l'écart cumulé au fil des km (choix de Greg) (demande de Greg du 3 novembre 2026, fait le même jour)
  - [x] 10 ter. Niveau ajusté par la FC (vitesse à 85 % de la LTHR, références sur 4 mois), réglages figés et vraie précision séparée de l'erreur sur les courses de réglage (3 novembre 2026, choix de Greg ; section 10 du brief)
  - [x] 11. Vérification ordinateur et mobile, v0.3.0
    - [x] Pages vérifiées en local sur ordinateur et à 390 px de large (aucun débordement, menu responsive), commit et tag `v0.3.0`, push, image construite par la CI (3 novembre 2026)
    - [x] Mise à jour du Synology et vérification sur le téléphone (Greg, 4 novembre 2026)
  - [x] 12. VAP selon la courbe de Strava au lieu de Minetti (4 novembre 2026, demande de Greg ; v0.4.0)
  - [x] 13. Limites à 95 % (Bland-Altman) dans la précision de l'estimateur, après comparaison avec la thèse de L. Lerebourg (4 novembre 2026, section 10 du brief ; v0.4.0)
  - [x] 14. Indice de confiance de chaque estimation, avec ses raisons (4 novembre 2026, demande de Greg, section 10 du brief ; v0.4.0)
  - [x] 15. Page Forme : VMA, VO2max estimée, FC au seuil (% de la FC max) et allure au seuil (demande de Greg du 4 novembre 2026, fait le même jour, section 10 du brief ; v0.4.0)
  - [x] 16. v0.4.0 : tag, CHANGELOG, README, image construite par la CI (4 novembre 2026) ; reste la mise à jour du Synology et la vérification sur le téléphone (Greg)
  - Points à trancher avec Greg au fil des étapes : terrain technique et chaleur (étape 6 ou plus tard), forme projetée à la date de la course (le coach de la phase 4 la fournira ; en attendant, forme actuelle maintenue)
  - Tranché : l'estimateur a son propre onglet dans le menu (3 novembre 2026)
- [x] Phase 4 — Coach (v1.0.0, 5 novembre 2026 ; section 6 du brief ; publiée avant les 2 semaines réelles, validation en usage, décision de Greg). Logique de plan à base de règles explicites, en fonctions pures testées ; tout reste utilisable sans LLM
  - [x] 1. Calendrier du coach, séparé des courses suivies (choix de Greg du 4 novembre 2026, section 10 du brief) : échéances A, B ou C (date obligatoire), pré-remplissage possible depuis une course suivie ; démarrage en 5 minutes (disponibilités et habitudes facultatives, déduites de l'historique sinon ; objectif proposé par l'estimateur, accepté ou modifié) (fait le 4 novembre 2026, onglet Coach)
  - [x] 2. Plan périodisé vers une course A : à rebours depuis la date (foncier, développement, spécifique, affûtage de 1 à 2 semaines), charge pilotée par la fitness visée le jour J (hausse hebdomadaire plafonnée, cycle 3 semaines de charge et 1 allégée), séances typées (footing, sortie longue, seuil, fractionné, côtes ; D+ et sorties longues proches du profil pour un trail), 80/20, jamais deux séances dures d'affilée, un jour de repos par semaine (fait le 4 novembre 2026, réglages de Greg : +5 de fitness par semaine, affûtage selon la durée, fitness la plus haute atteignable, allégée −30 % ; section 10 du brief)
  - [x] 3. Écran « Cette semaine » : séances prévues, séances faites détectées automatiquement dans les activités synchronisées, séance clé et ce qui peut sauter, prochaines courses avec compte à rebours et temps prévu (fait le 4 novembre 2026, sous-onglet par défaut du Coach ; semaine figée le lundi, choix à valider, section 10 du brief)
  - [x] 4. Bilan du dimanche (verdict sans jugement, séances faites face aux prévues, charge réalisée face à la prévue, orientation de la semaine suivante) et réajustement automatique : semaine chargée, séances manquées jamais rattrapées, fatigue ou forme trop basse, avance sur le plan ; notification le dimanche soir (fait le 4 novembre 2026 : ntfy, verdict séances et charge, semaine chargée à un tiers des séances en moins, choix de Greg ; plan ancré à sa semaine de départ ; reste à valider, section 10 du brief)
  - [x] 5. Temps prévu chaque semaine avec la fitness projetée au jour J (remplace la forme actuelle maintenue en phase 3), courbe face à l'objectif, objectif réajusté si l'écart dure 3 semaines (fait le 4 novembre 2026 : fitness la plus haute des 2 semaines avant la course, choix à valider, section 10 du brief)
  - [x] 6. Plusieurs courses : priorités A (affûtage complet), B (mini-affûtage), C (semaine allégée), récupération après chaque course selon durée, D+ et intensité, conflits signalés avec solutions au choix de Greg, résultat d'une course qui met à jour les suivantes, plan reconstruit après la course A (fait le 4 novembre 2026, avant l'étape 3 à la demande de Greg ; repères à valider, section 10 du brief)
  - [x] 7. Maintien de forme sans course prévue : plage de fitness tirée des 8 à 12 dernières semaines, semaine type, reprise progressive si la fitness passe durablement sous la plage ; bascules automatiques maintien, préparation, récupération (fait le 4 novembre 2026 ; repères à valider, section 10 du brief)
  - [x] 8. Orientation modifiable (maintien, reprise, foncier, vitesse, route longue, trail) et semaines particulières (vacances, Noël, déplacement, semaine chargée, maladie, blessure) à trois niveaux, avec l'effet affiché sur les échéances ; progression suspendue en cas de douleur (fait le 4 novembre 2026 ; repères à valider, section 10 du brief)
  - [x] 9. Disponibilités et habitudes (sortie habituelle gardée à sa place avec un rôle selon la phase), deux propositions par séance, bibliothèque de séances, variété des séances et des parcours habituels, indicateur de monotonie (fait le 4 novembre 2026 ; repères à valider, section 10 du brief)
  - [x] 9 bis. Fiche d'une échéance : nom cliquable, lien vers l'estimateur, temps de passage km par km pour un temps au choix (demande de Greg du 4 novembre 2026, fait le même jour)
  - [x] Pré-version v1.0.0-alpha (étapes 1 à 9 bis) pour test sur le Synology avant la fin de la phase (demande de Greg du 4 novembre 2026 ; image `1.0.0-alpha`, pas `latest`)
  - [x] 9 ter. Retours de Greg sur le plan (liste du 5 novembre 2026, fait le même jour) : optionnelles, FC d'endurance et VMA réglables dans l'admin, retour au calme, sorties longues, charge par séance, renfo, séances selon la course et la phase, programme du jour, séance idéale quand le temps du jour la tronque, unité des cibles au choix (section 10 du brief)
  - [x] 10. v1.0.0 : tag, CHANGELOG, README, image construite par la CI (5 novembre 2026) ; reste la mise à jour du Synology et la vérification sur le téléphone (Greg). Le reste de l'étape 10 d'origine (durée ou distance, séance de remplacement, compatibilité dans le bilan) passe en phase 5 (décision de Greg)
  - Points à trancher avec Greg au fil des étapes : pondérations et seuils des règles (hausse de charge, durée d'affûtage, compatibilité) ; tranché : onglet « Coach » dans le menu, notification par ntfy (4 novembre 2026)
  - Hors phase 4 : envoi des séances vers le calendrier Garmin, séance de remplacement, coach conversationnel (ex-phase 4 bis), tous en phase 5
- [x] v1.1.0 (5 novembre 2026) : préparations 5 et 10 km, objectif proposé à la fin du plan et verdict, effet des séances spécifiques, références de l'estimateur par courses et VMA (tests demi-Cooper détectés, base en version 20) ; reste la mise à jour du Synology (Greg)
- [ ] Phase 5 — Extensions (une idée à la fois, choisie par Greg ; version mineure à chaque idée livrée). Classement proposé le 5 novembre 2026, à revoir par Greg :

| Rang | Idée | Intérêt | Difficulté |
| --- | --- | --- | --- |
| 1 | ~~Sauvegarde automatique de la base et des fichiers d'origine~~ | Fait en v1.4.0 (23 décembre 2026) | |
| 2 | ~~Envoi des séances du coach vers le calendrier Garmin~~ | Fait en v1.6.0 (25 décembre 2026), sans alerte | |
| 3 | Boutons rapides sans LLM sur Cette semaine : fatigue, douleur, semaine chargée, sortie annulée, d'un geste sur mobile | Le coach réagit dans la semaine au lieu d'attendre le bilan du dimanche ; prépare le terrain du conversationnel | Facile |
| 4 | Contrôle des repères du coach en usage : pondérations (hausse de charge, affûtage, récupération) et modèle allure-pente en forte pente comparés aux sorties réelles (VAP prévue face à la VAP réelle en montée) | Rend fiables le plan et les estimations trail ; la VAP en montée paraît optimiste | Facile à moyenne |
| 5 | Séance de remplacement saisie par champs (type, durée ou distance, intensité, D+, jour), pourcentage de compatibilité, suggestion d'ajustement, compatibilité moyenne dans le bilan | Liberté de changer une séance en sachant ce que ça coûte au plan | Moyenne à difficile (pondérations à calibrer) |
| 6 | ~~Météo de chaque sortie (Open-Meteo)~~ ; reste possible : corriger de la chaleur l'EF, la forme du jour et l'estimateur | Affichée et effet mesuré en v1.6.0 (25 décembre 2026) | Moyenne |
| 7 | Sommeil, VFC et Body Battery Garmin croisés avec la charge ; alerte de fatigue | Détecte la fatigue avant qu'elle ne se voie dans les sorties | Moyenne |
| 8 | Application installable (PWA) : icône sur le téléphone, consultation hors ligne de la semaine | Usage quotidien plus simple sur mobile | Moyenne |
| 9 | Bilan annuel façon « Wrapped » (chiffres marquants, records, meilleure sortie) | Plaisir, à faire avant la fin de l'année | Moyenne |
| 10 | Suivi du matériel : km par paire de chaussures, alerte de remplacement | Utile, très simple | Facile |
| 11 | Barrières horaires sur un GPX, comparées aux temps de passage estimés | Sécurise les trails longs | Facile |
| 12 | Durée ou distance au choix dans les séances | Confort de lecture | Facile |
| 13 | Coach conversationnel et saisie en langage naturel (ex-phase 4 bis, LLM OVHcloud AI Endpoints : accès et modèles à vérifier, section 9 du brief) | Le plus agréable à l'usage, mais le moteur de règles fait déjà le travail | Difficile (LLM, coûts, garde-fous, rien appliqué sans accord) |
| 14 | Carte de toutes les traces (heatmap) et tuiles explorées | Plaisir de voir son terrain de jeu | Moyenne |
| 15 | ~~Montées et parcours récurrents classés comme des segments privés~~ | Fait en v1.9.0 (27 décembre 2026) | |
| 16 | Page « Qualité des données » dans l'admin (sorties sans FC ou GPS, noms Strava non associés) | Confiance dans les chiffres | Facile |
| 17 | Multi-utilisateurs | Famille ou club ; peu utile pour un seul coureur | Difficile |

  - [x] v1.2.0 (20 novembre 2026) : survol 3D du parcours sur la fiche de sortie (demande de Greg) ; reste la mise à jour du Synology et la vérification de la fluidité sur ordinateur et téléphone (Greg)
  - [x] v1.3.0 (23 décembre 2026) : survol 3D refait (demande de Greg : fluidité, tuiles, caméra, ligne décalée du rond ; suite du parcours cachée jusqu'au passage), testé par Greg sur un autre appareil avant les deux dernières retouches (départ plus rapide, suite cachée) ; reste la mise à jour du Synology (Greg)
    - `app/static/survol_scene.js` : relief, plan de vol (choix du cap et de l'inclinaison par programmation dynamique), tuiles à précharger, calque WebGL ; testé par `tests/survol_scene.test.mjs` (Node). `survol.js` : lecteur.
    - Limites connues, à reprendre au besoin :
      - Fluidité jugée bonne par Greg sur son appareil, non mesurée ici : la VM de dev n'a que 2 cœurs et pas de GPU. Ne pas y lancer plusieurs Chrome 3D (elle ne répond plus).
      - Relief des tuiles Terrarium (AWS, environ 30 m de résolution, zoom 13 au plus ici), pas le RGE ALTI de l'IGN : crêtes fines adoucies.
      - Fond OSM non préchargé (interdit par ses conditions d'usage) : tuiles visibles à l'arrivée hors de France.
      - Tuiles externes (IGN, OSM, AWS) : survol indisponible hors connexion ; photos IGN en France seulement (OSM ailleurs).
  - [x] v1.4.0 (23 décembre 2026) : sauvegarde automatique (idée 1) et suites de la revue du code demandée par Greg (synchro, rapidité, découpage) ; reste, par Greg, la mise à jour du Synology et le choix du dossier de sauvegarde sur un autre volume (README, `BACKUP_DIR`)
    - Moteur du coach : `coach_load` (charge et fitness), `coach_calendar` (jours, courses, périodes), `coach_sessions` (séances d'une semaine), `coach_season` (état commun qui avance de semaine en semaine), `coach_maintenance` (sans course), `coach_plan` (préparation, et point d'entrée des autres modules).
    - `app/cache.py` : résultats longs gardés tant que la base ne change pas ; lire `cache.version()` avant les données.
    - Routes des pages : fonctions ordinaires (`def`), jamais `async def` avec un calcul (corps lu par `RawBody`, testé).
  - [x] v1.5.0 (23 décembre 2026) : le plan du coach suit ce qui est fait (remarque de Greg : plan figé ; reconstruction automatique avec avertissement, son choix), comparaison avec et sans plan refaite, contenu des séances audité face à la littérature ; publiée avec l'accord de Greg ; reste, par Greg, la mise à jour du Synology et la validation des seuils (section 10 du brief)
    - `app/coach_follow.py` : semaines réellement courues, décrochage, allégée méritée, rythme réel, messages. Rien n'est stocké : tout se relit dans les sorties et les bilans figés.
  - [x] v1.5.1 (25 décembre 2026) : correction du survol 3D (signalé par Greg : pincer pour dézoomer pendant la lecture plantait l'onglet ; plan de vol invalide en vue libre) ; reste, par Greg, la mise à jour du Synology et la vérification sur le téléphone
  - [x] v1.6.0 (25 décembre 2026, deux idées dans une version, accord de Greg) ; reste, par Greg, le tag, la mise à jour du Synology et les deux essais ci-dessous
  - [ ] Séances du coach envoyées sur la montre (v1.6.0, idée 2, choix de Greg du 25 décembre 2026 : bouton par séance, aucune alerte) ; codé et testé avec un faux compte Garmin ; reste l'essai par Greg avec son vrai compte et sa montre
    - `app/watch.py` : conversion d'une séance en entraînement Garmin (texte des étapes contrôlé par leur durée), envoi, mise à jour, retrait ; table `watch_workouts` (migration 21).
  - [ ] Météo des sorties (v1.6.0, idée 6, choix de Greg du 25 décembre 2026, section 10 du brief : Open-Meteo, position arrondie, afficher puis mesurer l'effet de la chaleur, calculs inchangés) ; codé et testé avec des réponses simulées (service injoignable depuis la session) ; reste la vérification par Greg des températures sur ses sorties
    - `app/weather.py` : demande arrondie, moyenne sur la sortie, lots du planificateur (`WeatherJob`), effet de la chaleur (`heat_points`, `heat_effect`) ; table `activity_weather` (migration 22).
  - [x] v1.7.0 (25 décembre 2026) : huit améliorations proposées et acceptées en bloc par Greg (détail en section 10 du brief) ; reste, par Greg, le tag, la mise à jour du Synology, les essais réels (montre, prévisions) et la validation des seuils
    - `app/race_plan.py` (étapes d'une course, ravitaillement), `app/forecast.py` (prévisions, créneaux), `app/explain.py` (phrase d'une sortie), `app/endurance.py`, `app/stride.py`, `app/coach_reliability.py` ; classe CSS `detail-only` pour les blocs du mode détaillé.
  - [x] v1.8.0 (26 décembre 2026) : deux graphiques choisis par Greg, FC à la même vitesse par année (page Forme) et préparations de course comparées (page Courses) ; reste, par Greg, le tag, la mise à jour du Synology et la validation des seuils (section 10 du brief)
    - `app/progress.py` : `heat_correction` (chaleur retirée de la FC, ou sorties à 25 °C et plus écartées), `hr_curves`, `hr_change`, `preparations` ; tout se calcule à l'affichage, rien n'est stocké.

  - [ ] v1.9.0 (27 décembre 2026, demande de Greg : « Fais tout et propose une 1.9 ») : codée et testée, à relire par Greg ; reste le tag, la mise à jour du Synology et la validation des seuils sur ses vraies sorties (section 10 du brief)
    - `app/sync_health.py` (panne de synchro ; `Coach.held_plan` garde le plan du dernier lundi connu), `app/hr_clean.py` (FC aberrante), `metrics_job.params_on` (réglages datés), `app/climb_routes.py` et `app/climbs_job.py` (montées récurrentes), `app/descent.py`, `app/session_targets.py`, `metrics.decoupling_gap` ; migration 24.
    - `tests/parcours.py` fabrique des sorties vallonnées dans un lieu imaginaire.

  - [ ] v1.10.0 (1er janvier 2027, demande de Greg : sommets dans le survol 3D, « un peu moins monotone ») : codée et testée avec des tuiles et des réponses OpenStreetMap simulées ; reste, par Greg, la relecture, le tag, la mise à jour du Synology, la vérification des noms et de la fluidité
    - `app/summits.py` (arrêts, noms, `SummitJob`), table `summit_cells` (migration 25) ; `holdPose`, `brake`, `nextStop` dans `survol_scene.js`, étiquettes et fiche dans `survol.js`.
    - Coureur caché en changeant de versant (signalé par Greg le même jour) : `hides`, sans tolérance, dans le plan de vol ; bandeau de chiffres sur téléphone. Vérifié sur des reliefs simulés ; reste à confirmer par Greg sur ses sorties.
    - Fonds Plan IGN HD (`IGNF_PLAN-IGN-HD`, licence ouverte, zooms 6 à 18, blanc hors LiDAR : repli sur le Plan IGN dans `TileCache`) et OpenTopoMap (non préchargé) : demande de Greg du 1er janvier 2027.

  - [ ] v1.10.1 (1er janvier 2027, remarques de Greg après installation de la 1.10.0) : caméra du survol aux changements de versant, Plan HD par défaut ; reste, par Greg, le tag, la mise à jour du Synology et la vérification sur ses sorties
    - `survol_scene.js` : plan de vol en temps de film (`clockOf` : ralentis `paceAt` et arrêts `stops` compris), deux passes ; `planAt(plan, t, u)` en temps de course, `filmAt(plan, w)` en temps de film.

  - [ ] v1.10.2 (1er janvier 2027, remarque de Greg : la 1.10.1 n'a rien changé, il faut le versant de face et le tracé visible) : reste, par Greg, le tag, la mise à jour du Synology et la vérification sur sa sortie du Mont Jalla
    - `planFlight` : `flank` (versant sous le coureur) et `facing` (côté de l'œil), poids `FACE` et `TRACE`. Réglé sur le vrai relief du Jalla (tuiles Terrarium), parcours reconstitués.

  - [ ] v1.11.0 (1er janvier 2027, demande de Greg : relief LiDAR HD dans le survol) : codée et testée avec un relief simulé au format de l'IGN ; reste, par Greg, le tag, la mise à jour du Synology et la vérification (netteté, fluidité sur téléphone, temps d'ouverture). Reprend aussi les changements prévus en v1.10.3, jamais publiée.
    - `survol_scene.js` : `reliefMaker` (WMS-R de la Géoplateforme, `image/x-bil;bits=32`, trous bouchés par la source suivante), `demPng`, `loadRelief` et `reliefSampler` à deux niveaux. `survol.js` : `FINE_RELIEF`, `setMesh` (réglages internes de MapLibre : à revérifier à chaque mise à jour de la bibliothèque).

  - [ ] v1.10.3, reprise dans la v1.11.0 (1er janvier 2027, quatre remarques de Greg sur la 1.10.2, dont il juge la caméra « bien mieux ») : recul par défaut, vue d'ensemble finale, points hauts sans nom, freinage, et couleur par défaut (pente en trail et randonnée, allure sur route) ; reste, par Greg, le tag, la mise à jour du Synology et la vérification
    - `followDistance`, `brake`, `HOLD_S` et `WIDE` dans `survol_scene.js` ; `frameAll` dans `survol.js`.

  - [ ] v1.11.1 (1er janvier 2027, demande de Greg, qui juge la 1.11.0 « parfaite ») : D+ cumulé dans le bandeau du survol (`flyover.running_gain`), vitesse 2× par défaut ; reste, par Greg, le tag et la mise à jour du Synology

  - [ ] v1.13.0 (2 janvier 2027, demande de Greg : l'archive Strava ne garde ni heure ni position, vérifié sur sa vraie archive ; ses originaux sont dans Synology Photos) : codée et testée avec une photothèque fabriquée ; reste, par Greg, le tag, le montage du dossier, la mise à jour du Synology et la vérification des photos reconnues
    - `app/photo_library.py` (`LibraryJob` : index par lots dans `data/photo_library.db`, à part pour ne pas vider `app/cache.py` à chaque lot ; `signature`, `best_match`) ; placement au doigt dans `photos.js` ; migration 27.

  - [ ] v1.12.0 (2 janvier 2027, demande de Greg : photos de l'archive Strava, cachées par défaut puis sur le tracé, et sorties Garmin renommées avec les noms Strava) : codée et testée avec une archive fabriquée et un faux compte Garmin ; reste, par Greg, le tag, la mise à jour du Synology, la vérification avec sa vraie archive (photos trouvées, position ou heure encore présentes) et un premier renommage sur une seule sortie
    - `app/photos.py` (extraction par lots `PhotoJob`, `place`), `app/garmin_names.py` (`Renamer`), `app/static/photos.js` (galerie, carte 2D, visionneuse, `window.GFTPhotos` pour le survol) ; migration 26.

  - [ ] v1.11.2 (2 janvier 2027, remarque de Greg : trace décollée du relief au Grand Ferrand) : `draper` dans `survol_scene.js` pose la trace sur les tuiles et le maillage réellement dessinés ; `track.z` reste la référence de la caméra ; reste, par Greg, le tag, la mise à jour du Synology et la vérification

  Les autres idées notées (section 7 du brief : sortie moyenne, zones de forme en % de la fitness, progression d'une saison à l'autre, alertes intelligentes, rapport hebdomadaire, autres sources de FIT, replay fantôme, assistant SQL en langage naturel) restent en réserve.

## Commandes

- Tests : `.venv/Scripts/python -m pytest -q` ; lint : `.venv/Scripts/python -m ruff check app tests`
- Lancer en local : `DATA_DIR=./data-dev .venv/Scripts/python -m uvicorn app.main:app`
- Serveur de test pour Greg : en arrière-plan, sur `127.0.0.1:8000` avec `DATA_DIR=./data` et les variables de `.env` ; identifiant `greg` et mot de passe temporaire généré à la session (`secrets.token_urlsafe`, haché par `app.auth.hash_password`), passé au seul processus via `ADMIN_USER` et `ADMIN_PASSWORD_HASH`, jamais écrit dans `.env` ni dans le dépôt ; le donner à Greg dans la conversation. Ouvrir l'onglet sur `http://localhost:8000/<page>` et redémarrer le serveur après chaque modification du code Python.
- Pas de Docker sur le poste de dev : l'image est construite par la CI (tag `vX.Y.Z`) ou sur le Synology.

## Structure

- `app/` : nouvelle application (FastAPI). `app/migrations/NNNN_nom.sql` : migrations, jamais modifiées une fois commitées.
- `tests/` : pytest. `tests/fit_builder.py` fabrique des FIT de test : jamais de vrai FIT de Greg dans le dépôt (traces GPS).
- `.github/workflows/` : CI (lint, tests) et publication de l'image sur tag `vX.Y.Z`.
- Dépôt : `github.com/georgieboyfr/garmin-fitness-trend` (public), poussé en SSH via l'alias `github-garmin-fitness-trend` (clé de déploiement du serveur de dev).

## Données locales (poste de dev)

`data/trend.db`, `data/fit/`, `data/series/`, `data/dem/`, `data/strava/`, `data/photos/` (photos réduites, reconstruites depuis l'archive), `data/garmin_tokens/`, `data/gpx/` (parcours importés dans l'estimateur). L'ancienne application (supprimée en 0.1.0, voir l'historique Git) utilisait `data/fitness.db` et `data/garth_tokens/`.
