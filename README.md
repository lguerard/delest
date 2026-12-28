# Délest

*Français · [English](README.en.md)*

Remplace un film ou une saison complète par une release **plus légère au
contenu identique**, via Radarr et Sonarr. Ils ne remplacent jamais un
fichier pour gagner de la place : Délest cherche, choisit, grabbe et importe
par-dessus l'ancien fichier.

- **Un titre à la fois**, le plus lourd par minute d'abord (films et saisons
  en alternance), toutes les `DELEST_INTERVAL_MINUTES`. Un titre vérifié sans
  résultat est revu après `DELEST_RECHECK_DAYS`.
- **Même contenu** : la VF dans un profil MULTi (dans un profil VO, une VO
  seule peut remplacer une MULTi et inversement), 2160p, HDR, la même version
  (director's cut, extended… lus dans le nom, et durée réelle comparée à TMDb
  pour un fichier au nom muet), jamais plus courte. Score à moins de 400 de
  l'actuel, sinon Radarr/Sonarr reprendraient l'ancienne release.
- **Saison complète** au sens de Sonarr : tous ses épisodes diffusés et
  surveillés ont un fichier (un épisode non surveillé et absent ne compte pas).
- **Au plus `DELEST_RATIO`** de la taille actuelle (60 % par défaut, réglable
  aussi dans la page et l'appli, de 20 à 90 %), et jamais sous le plancher de
  taille de la qualité.
- **Prudent avec les indexeurs** : en pause tant qu'un indexeur est en échec
  (santé Radarr/Sonarr), un titre dont la recherche échoue est mis de côté
  24 h, une seule alerte par souci. Animes exclus avec Sonarr v4 (il cherche
  une saison d'anime épisode par épisode : des centaines de requêtes).
- Au plus `DELEST_MAX_PENDING` remplacements en cours en parallèle (3 par
  défaut, réglable aussi dans la page et l'appli, de 1 à 10) ; plein, Délest
  attend qu'un remplacement soit importé avant de vérifier le titre suivant.
  Un remplacement jamais arrivé en 7 jours est abandonné ; plus tôt si le
  rapatrieur dit que son torrent a disparu (`gone`, voir plus bas), ou à la
  main (« abandonner », page et appli). L'ancien fichier reste.
- **Versions longues signalées** : les films qui existent en version longue,
  ou dans un autre montage que la version longue déjà là, sont listés dans la
  page, à prendre ou non (voir plus bas).

## Imports

Radarr/Sonarr refusent le fichier plus léger (« pas une amélioration ») ;
Délest l'importe de force (commande `ManualImport`), de deux façons :

- **File d'attente** (`DELEST_QUEUE_IMPORT=true`, par défaut) : téléchargé
  par le client de Radarr/Sonarr, le remplacement reste bloqué dans leur file ;
  Délest l'y trouve (toutes les 2 min) et l'importe par son hash.
- **Hook** (`DELEST_HOOK_PORT`, 8090 dans l'image) : un outil qui rapatrie les
  téléchargements lui-même (flood-sync, depuis une seedbox) passe chaque
  téléchargement arrivé :

  | Requête | Réponse |
  |---|---|
  | `POST /hook/import` `{"hash": "...", "path": "/downloads/..."}` | `{"imported": true/false, "rejected": true/false, "pending": [hashes], "pending_since": {hash: grab}}` |
  | `POST /hook/sync` `{"seedbox_guard": {...}, "gone": {hash: grab}}` (facultatifs) | `{"pending": [hashes], "pending_since": {hash: grab}}` |

  `imported: false` : pas un remplacement attendu, l'import normal suit.
  `rejected: true` (avec `imported: true`) : le remplacement perdrait une
  langue (voir plus bas), rien n'est importé, le téléchargement peut être
  supprimé. Une erreur 503 : langues invérifiables pour l'instant, le
  remplacement reste attendu (à reproposer plus tard).
  `pending` : les remplacements attendus, pour les retenir si Délest ne
  répond plus. `pending_since` : l'heure (epoch) du grab de chacun ; un
  torrent déjà rapatrié autrefois est à rapatrier de nouveau une fois par
  grab (la même release retentée plus tard est un nouveau grab).
  `gone` : les remplacements attendus dont le torrent n'existe plus, avec
  leur `pending_since` ; Délest ne les attend plus.
  `seedbox_guard` : l'état du garde-fou de place de la seedbox,
  affiché dans la page (sans nouvelles depuis 15 min, elle le dit).

Les deux voies peuvent tourner ensemble : un remplacement n'est importé
qu'une fois.

**Garde-fou** : Délest n'importe jamais un fichier rangé dans la bibliothèque
(sous une racine de Radarr/Sonarr ou dans le dossier du titre), ni, avec
`DELEST_DOWNLOADS_DIR`, un fichier hors des téléchargements. Un tel fichier
est écarté (journal, une alerte par jour) ; Radarr/Sonarr injoignables pour
le vérifier : rien n'est importé, le remplacement reste attendu. Importer un
fichier de la bibliothèque sur lui-même le fait supprimer par l'*arr.

**Fichier changé entre-temps** : si Radarr/Sonarr ont remplacé le fichier
pendant que le remplacement téléchargeait (une 2160p enfin sortie, par
exemple), le nouveau fichier reste ; le remplacement est abandonné (journal,
notification), répondu `rejected: true` au hook. Pour une saison, un seul
épisode changé suffit.

## Langues

Le nom d'une release ne dit pas tout : avant d'importer, Délest **lit les
pistes du fichier téléchargé** (Matroska et MP4, sans outil externe). Il doit
garder toutes les langues audio de l'actuel et ses sous-titres intégrés
**français** (lus par Radarr/Sonarr ; pour une saison, ceux que tous ses
épisodes ont). Sinon il est **écarté** : l'ancien fichier reste, la release
n'est plus jamais reprise, le titre est mis de côté 24 h, et le journal dit
ce qui manquait (« audio fr », « sous-titres en »…).

- **Profil VO** (la VF n'y compte que 50 : pas du contenu) : seule la VO
  (langue originale du titre dans Radarr/Sonarr) est exigée en audio, comme
  au choix de la release ; une VO seule peut remplacer une MULTi. Les
  sous-titres exigés le restent.
- Délest doit voir le téléchargement **au même chemin** que Radarr/Sonarr
  (monter `/downloads` en lecture seule). Fichier introuvable : rien n'est
  importé, une alerte par jour, le remplacement reste attendu.
- Un format illisible (AVI…) est écarté : rien ne prouve qu'il garde les
  langues.
- Sous-titres exigés : `DELEST_SUBTITLE_LANGUAGES` (`fr` par défaut ; `*`
  tous ceux de l'actuel ; vide aucun ; ou une liste, `fr,en`), réglable
  aussi dans la page (carte « Sous-titres exigés »).
- `DELEST_LANGUAGES=fr,en` ne garde que ces langues-là (un sous-titre
  japonais de l'ancien fichier n'est alors plus exigé). Les sous-titres
  externes (`.srt`) restent à Bazarr.
- Avec la file d'attente, un remplacement écarté y reste : à retirer dans
  Radarr/Sonarr.

### Sous-titres : intégrés d'abord, Bazarr ensuite

Avec `DELEST_BAZARR_URL` et `DELEST_BAZARR_API_KEY`, un fichier à qui il ne
manque **que** des sous-titres intégrés n'est pas écarté d'office : Délest
demande à Bazarr (recherche manuelle, tous ses fournisseurs) s'il a des
sous-titres dans chaque langue qui manque, pour le film ou pour **chaque
épisode** de la saison. Oui : le remplacement est importé et Bazarr ajoute
les sous-titres au nouveau fichier (dès que Radarr/Sonarr lui signalent le
changement de fichier, en direct par défaut ; sinon à sa recherche des
manquants, toutes les 6 h par défaut). Non : écarté, comme avant.

- Un audio perdu ou des pistes illisibles : écarté sans demander à Bazarr.
- Ne comptent que les sous-titres que Bazarr prendrait de lui-même : pas
  les forcés, et au moins son score minimal (Réglages > Sous-titres ; 70 %
  films, 90 % épisodes par défaut). La langue doit être dans le profil de
  langues du titre dans Bazarr.
- Bazarr cherche pour le fichier **encore dans la bibliothèque** (il ne voit
  pas le téléchargement) : la langue existe pour ce titre ; la
  synchronisation sur la nouvelle release reste à Bazarr.
- La recherche peut prendre plusieurs minutes (une par épisode) : elle
  tourne à part et l'import attend (flood-sync réessaie). Bazarr
  injoignable : réessayé toutes les 30 min, écarté au 3ᵉ échec.

## La page

Sur `DELEST_PORT` (8098) : titres vérifiés et pourquoi rien n'a été pris,
release par release, file d'attente, remplacements en cours, exclus,
journal, état de la seedbox (avec le hook ; le dernier relevé est gardé
d'un redémarrage à l'autre). Réglages : le rythme, la taille maximale, les
sous-titres exigés, et les titres exclus à la main (un film, ou une série
entière depuis l'une de ses saisons, rétablissables dans « Exclus »).

En haut, un ballon porte les quatre prochains titres (en Go) : il monte à
mesure que la vidéothèque est vérifiée, et lâche le sac d'un titre remplacé.
Le bouton du bas cherche plus léger pour le premier de la file. Les polices
(Sofia Sans, licence OFL) sont servies par Délest ; seules les affiches
viennent d'Internet (TMDB).

**Place gagnée** : chaque remplacement importé est noté pour de bon dans
`slim_gains.json`. Le total, la courbe et les plus gros allègements en
viennent : un titre revu plus tard, ou allégé deux fois, garde ses gains.

**Revérifier** : le bouton « revérifier » d'un titre déjà vérifié (ou « en
premier » dans la file) le remet en tête de file : Délest le vérifie au
prochain tour de son genre, avec ses règles habituelles. Il peut aussi
retenter les releases déjà écartées pour leurs langues (après avoir assoupli
les sous-titres exigés, par exemple), revérifiées à l'import.

**Place sur le serveur** : la place libre vue par Radarr et Sonarr (un disque
partagé compte une fois) et une estimation de ce qui reste à gagner, d'après la
part des titres vérifiés que Délest a pu alléger et leur gain moyen. Dans les
réglages, chaque taille maximale dit ce qu'elle changerait : les titres déjà
vérifiés qui auraient une release assez légère, ou ceux qui sortiraient de la
file.

**Exclure depuis Radarr ou Sonarr** : un film ou une série qui porte
l'étiquette `delest-ignore` n'est jamais vérifié ni remplacé, et ses versions
longues ne sont pas signalées. Il apparaît dans « Exclus » ; pour le rétablir,
retirer l'étiquette. La recherche à la main reste possible.

**Trier et filtrer** : les listes des titres vérifiés, de la file et des exclus
se trient (taille, lourdeur, dernière vérification, place gagnée) et se filtrent
(résolution des films, taille, releases déjà écartées). L'ordre de la file, lui,
ne change pas.

**Pause et vérification immédiate** : « Pause » arrête les
vérifications automatiques, même après un redémarrage ; ce qui est en cours
arrive quand même, et la recherche à la main reste possible. « Vérifier
maintenant » passe au prochain titre sans attendre (deux minutes au moins entre
deux, chacune interroge tous les indexeurs). La page et l'application se
mettent à jour dans les dix secondes dès qu'il se passe quelque chose.

**Fiche d'un titre** : son affiche, son nom ou son sac sous le ballon ouvre la version présente sur
le serveur, lue dans Radarr/Sonarr : qualité, taille, vidéo (codec, HDR),
chaque piste audio, sous-titres, version, groupe, fichier ; pour une saison,
ce qui change d'un épisode à l'autre (« Français (7 sur 9) »). Elle dit aussi
la taille que Délest accepterait, ce qu'il a déjà fait du titre, les releases
écartées et pourquoi ; et permet de l'exclure ou de le remettre en tête.

**Rechercher à la main** : le bouton « rechercher » d'un titre (vérifiés,
file d'attente) interroge les indexeurs et liste les releases qui gardent ce
que l'actuelle a (pack de la saison, même résolution ou mieux, même contenu,
même version), chacune avec l'étape où Délest s'arrêterait et pourquoi,
celle qu'il prendrait seul, et celles déjà écartées pour leurs langues ; les
autres sont repliées, jamais proposées. « Prendre » télécharge celle
choisie, même si Délest ne l'aurait pas prise (score, taille exacte), à
condition qu'elle soit plus légère que l'actuelle ; elle arrive et remplace
l'ancien fichier comme les autres, langues vérifiées à l'import. Une à la
fois par titre.

**Versions longues** : l'onglet du même nom liste les films dont une version
longue que le fichier n'est pas (extended, director's cut, uncut, final cut…
ou « version longue » dans le nom) existe chez les indexeurs, avec la même
résolution ou mieux et le même contenu (VF, HDR…). Une notification par
version trouvée (une seule fois). « Choisir… » relance la recherche du film et
propose ces versions, même plus lourdes ; celle prise remplace l'ancien
fichier après la vérification des langues, et Délest ne revient ensuite jamais
à la version cinéma. Sans choix, il ne prend une version longue que si elle
est nettement plus légère, comme n'importe quel allègement. « masquer » : ne
plus signaler ce film. Pour un film déjà en version longue, ce sont les autres
montages (un director's cut face à un extended) : aucun indexeur ne donne leur
durée, Délest la lit donc dans le fichier arrivé et écarte une version plus
courte que l'actuelle ; rien n'est signalé si le nom du fichier ne dit pas
quelle version il est. Une fois un montage choisi et arrivé, ceux laissés de
côté ne sont plus reproposés. Les versions longues sont repérées pendant les
vérifications habituelles, sans requête de plus, et par une recherche à part
pour les films que Délest ne vérifie pas (déjà légers) : un film toutes les
`DELEST_LONG_SCAN_MINUTES`, les plus connus d'abord, chacun revu après 60
jours ; le rythme se règle dans l'onglet, jusqu'à l'arrêt. Séries non
concernées. La version est lue dans le titre de la release, et dans tous les
noms qu'a eus le fichier (« Director.Cut », « DC », « Version intégrale »…
compris) ; la description d'un torrent n'est pas transmise par Radarr.

**Dossiers non suivis** : l'onglet « Non suivis » liste les dossiers des
dossiers racines de Radarr/Sonarr qu'aucun des deux ne suit (déposés à la
main, par exemple). Rien ne se passe sans un choix, dossier par dossier :
« Surveiller… » cherche le titre (nom du dossier, ou `tmdb:…`/`tvdb:…`),
puis l'ajoute à Radarr ou Sonarr **à ce dossier même**, avec le profil de
qualité choisi, sans recherche, téléchargement ni déplacement. L'*arr
reconnaît le fichier déjà là, et Délest le vérifie ensuite comme les autres.
Un dossier qui contient plusieurs films est à séparer d'abord ; « masquer »
le retire de la liste (rétablissable). Un dossier dont le nom porte l'id
(`[tmdbid-N]`, `[tvdbid-N]`) d'un titre déjà suivi ailleurs est un
**doublon** : rangé à part quand ce titre a son fichier (à masquer ou
supprimer à la main) ; quand c'est un film suivi sans fichier,
« Rattacher… » fait reprendre ce dossier à sa fiche Radarr, sans
déplacement. Les fichiers posés directement à la
racine, hors d'un dossier, n'y figurent pas.

**Pas de connexion** : la page reste sur le réseau local, jamais exposée sur
Internet sans une authentification devant (Cloudflare Access ou
équivalent). Ses réglages refusent les requêtes envoyées par un autre site
(origine vérifiée, JSON obligatoire). Le port du hook ne se publie jamais :
seuls les conteneurs du même réseau docker l'utilisent.

## Application Android

Une application native (Kotlin, Jetpack Compose), avec le décor et les
couleurs de la page (la montgolfière et ses sacs) et ce qu'elle montre :
aperçu, vérifiés et leur détail release par release, file d'attente, exclus,
journal, rythme et exclusions, versions longues et dossiers non suivis (menu ⋮). Android 8 minimum.

1. Télécharger `delest-x.y.z.apk` dans les
   [Releases](https://github.com/lguerard/delest/releases) (étiquettes
   `app-v…`) et l'installer (autoriser les sources inconnues).
2. Saisir l'adresse de la page, par exemple `192.168.1.10:8098`.
3. Pour le widget : appui long sur l'écran d'accueil, « Widgets », « Délest ».
   Il montre la place gagnée, les remplacements en cours et l'avancement, à
   jour toutes les 30 minutes environ et à chaque ouverture de l'application.
   Loin du réseau du serveur, il garde les derniers chiffres et leur date.

Elle parle à l'API de la page : même réseau local, ou Tailscale. Aucune
adresse n'est inscrite dans l'application, et la page ne doit pas pour
autant être exposée sur Internet. Les APK sont signés par une clé fixe du
dépôt (`android/app/stable.keystore`) : une nouvelle version s'installe
par-dessus l'ancienne.

Compilation par GitHub Actions (`.github/workflows/android.yml`) ; une
version publiée vient d'une étiquette `app-v1.2.3` ou de « Run workflow »
avec une version. En local : `cd android && ./gradlew assembleRelease`
(JDK 17, SDK Android).

## Lancer

Image `ghcr.io/lguerard/delest:latest` (et `:X.Y.Z`, `:sha-<commit>`),
publiée après le selftest à chaque changement du serveur sur `main` : une
nouvelle version `vX.Y.Z` (release GitHub, notes = le message du commit),
inscrite dans l'image (`DELEST_VERSION`, étiquette OCI) pour les outils de
mise à jour comme updock. Les étiquettes `app-v…` sont celles de
l'application Android.

```yaml
services:
  delest:
    image: ghcr.io/lguerard/delest:latest
    environment:
      - DELEST_ENABLED=true
      - RADARR_URL=http://radarr:7878
      - RADARR_API_KEY=${RADARR_API_KEY}
      - SONARR_URL=http://sonarr:8989
      - SONARR_API_KEY=${SONARR_API_KEY}
      - TZ=Europe/Paris
    volumes:
      - ./config/delest:/config
      - /srv/downloads:/downloads:ro   # même chemin que dans Radarr/Sonarr
    ports:
      - "8098:8098"          # la page, LAN ; 8090 (hook) jamais publié
    restart: unless-stopped
```

| Variable | Défaut | Rôle |
|---|---|---|
| `DELEST_ENABLED` | `false` | `false` : la page seule, aucune recherche |
| `RADARR_URL`, `RADARR_API_KEY` | | Radarr (films) ; vide = pas de films |
| `SONARR_URL`, `SONARR_API_KEY` | | Sonarr (saisons) ; vide = pas de séries |
| `RADARR_PUBLIC_URL`, `SONARR_PUBLIC_URL` | | leur adresse dans un navigateur (`https://radarr.exemple.fr`), pour les liens de la page et de l'application ; vide = la machine de Délest, ports 7878 et 8989 |
| `DELEST_INTERVAL_MINUTES` | `30` | un titre vérifié par intervalle (réglable dans la page, 5 à 720) |
| `DELEST_RATIO` | `0.6` | taille maximale du remplacement, part de l'actuelle |
| `DELEST_RECHECK_DAYS` | `14` | délai avant de revoir un titre sans résultat |
| `DELEST_SEASON_MIN_AGE_DAYS` | `14` | une saison terminée depuis moins longtemps attend |
| `DELEST_MAX_PENDING` | `3` | remplacements en cours au plus (réglable dans la page, 1 à 10) |
| `DELEST_IGNORE_TAG` | `delest-ignore` | étiquette Radarr/Sonarr des titres à laisser tranquilles (plusieurs : séparées par des virgules) ; vide = aucune |
| `DELEST_LOW_SPACE_GB` | `100` | sous cette place libre, les titres les plus gros passent d'abord ; `0` = jamais |
| `DELEST_LONG_SCAN_MINUTES` | `120` | recherche à part des versions longues : un film par intervalle ; `0` = jamais (réglable dans la page, 30 à 1440) |
| `DELEST_QUEUE_IMPORT` | `true` | importer depuis la file de Radarr/Sonarr |
| `DELEST_PORT` | `8098` | la page ; `0` = pas de page |
| `DELEST_HOOK_PORT` | `8090` (image) | le hook ; `0` = pas de hook |
| `DELEST_DOWNLOADS_DIR` | | dossier des téléchargements, tel que Radarr/Sonarr le voient (`/downloads`) : rien n'est importé hors de lui ; vide = pas vérifié |
| `DELEST_CHECK_LANGUAGES` | `true` | lire les pistes avant d'importer ; `false` = ne pas vérifier les langues |
| `DELEST_LANGUAGES` | | langues à garder (`fr,en`) ; vide = toutes celles de l'actuel |
| `DELEST_SUBTITLE_LANGUAGES` | `fr` | sous-titres exigés, parmi ceux de l'actuel : `fr,en`, `*` tous, vide aucun (la page peut le changer) |
| `DELEST_BAZARR_URL` | | Bazarr (`http://bazarr:6767`), pour les sous-titres absents du fichier ; vide = pas de Bazarr |
| `DELEST_BAZARR_API_KEY` | | sa clé d'API (Bazarr > Réglages > Général) |
| `DELEST_CONFIG_DIR` | `/config` | état, historique, réglages, exclus |
| `DELEST_LEGACY_DIR` | | état à reprendre une fois (celui de l'allègement de flood-sync) |
| `NTFY_TOPIC`, `NTFY_URL`, `NTFY_TOKEN` | | notifications ntfy ; sujet vide = aucune |
| `NTFY_EVENTS` | `slim` | `slim` : remplacements, rien de plus léger, alertes |

## Code

| Module | Rôle |
|---|---|
| `common` | variables d'environnement, journal, API Radarr/Sonarr, ntfy |
| `state` | réglages, état, exclus, historique |
| `rules` | quels titres vérifier, quelle release garde le même contenu |
| `engine` | vérification d'un titre : recherche, grab, alertes, rythme |
| `longcuts` | versions longues à signaler, leur recherche à part |
| `details` | fiche d'un titre : la version présente sur le serveur |
| `manual` | recherche lancée à la main, release choisie |
| `importer` | imports (hook, file d'attente), reprise d'un ancien état |
| `hooks` | serveur du hook, état de seedbox-guard reçu |
| `space` | place libre, place encore à gagner, effet d'une autre taille maximale |
| `web` | la page et son API (`ui.html`) |
| `cli` | boucle principale, ligne de commande |
| `tests` | selftest |

```bash
pip install .
python -m delest --selftest     # vérifications sans réseau
```

## Origine

Extrait de `lguerard/flood-sync` (l'« allègement »), qui garde un client du
hook.

## Licence

[MIT](LICENSE).
