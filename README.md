# Sous-bois

Du nuage de points LiDAR HD de l'IGN au terrain nu, aux hauteurs et aux arbres.

**Démo dans le navigateur :** `docs/index.html` (nuage 3D réel, coupe interactive, mesures de qualité).

![L'interface : carte, arbre sélectionné et sa silhouette](docs/interface.png)

**Maquette :** conçue dans Figma, puis codée en HTML, CSS et JavaScript sans framework.

## Pourquoi

L'IGN diffuse déjà des modèles de terrain, de surface et de hauteur tirés du LiDAR HD. Cet outil part du nuage de points et ajoute ce que ces rasters ne donnent pas : un inventaire des arbres, une carte de confiance du terrain et une mesure d'erreur sur votre propre zone.

J'ai construit une première chaîne LiDAR pendant mon stage au Parc naturel régional Oise-Pays de France (1 428 dalles, environ 280 Go). Son code appartient au Parc. Ce dépôt est une réécriture personnelle, sans code ni donnée du Parc.

## Essayer

```bash
pip install -e .
python -m sousbois.serveur                   # interface, sur http://localhost:8000
python -m sousbois data/demo sorties -j 2    # ligne de commande
```

Avec Docker : `docker compose up --build`, puis http://localhost:8000. Les dalles se déposent dans `donnees/`.

Pour vos propres données, téléchargez des dalles sur [cartes.gouv.fr](https://cartes.gouv.fr/telechargement/IGNF_NUAGES-DE-POINTS-LIDAR-HD).

## Ce qui sort

| Fichier | Contenu |
|---|---|
| `mnt`, `mns`, `mnh` | terrain, surface, hauteur (GeoTIFF COG et mosaïque VRT) |
| `ombrage`, `micro_relief` | lecture du relief, fossés et talus |
| `distance_sol` | distance au point sol mesuré le plus proche |
| `arbres.gpkg` | un houppier par arbre, avec hauteur et surface |
| `bilan.json` | densité, validation, temps et erreurs par dalle |

## Choix techniques

- **Terrain par triangulation.** Les points sol sont moyennés par cellule en x, y et z avant la triangulation. La moyenne reste sur le plan local, donc une pente ne crée pas de biais.
- **Marge entre dalles.** Chaque dalle lit 25 m chez ses voisines. Avec un fichier COPC, seuls les blocs utiles sont décompressés.
- **Arbres.** Recherche de sommets avec une fenêtre qui grandit avec la hauteur (Popescu et Wynne, 2004), puis découpage par ligne de partage des eaux. Seul le sommet décide de la dalle, ce qui évite les doublons.
- **Reprise.** L'empreinte d'une dalle dépend de son fichier, de ses voisines, des réglages et de la version du code. Si une voisine arrive plus tard, la dalle est recalculée.
- **Interface.** FastAPI sert une page qui fonctionne hors ligne : Leaflet et les polices sont fournis. Elle vise une personne sur son poste, sans comptes ni authentification, et n'écoute que sur la machine locale.
- **Processus en mode `spawn`.** Le mode `fork` bloquait dès que le serveur web ou pyarrow avait ouvert des fils d'exécution.

## Mesures

Sur l'extrait réel (1 ha, 276 547 points, pas de 0,5 m) :

| Mesure | Résultat |
|---|---|
| Erreur du terrain, points isolés retirés | 3,0 cm RMSE |
| Erreur du terrain, blocs de 5 m retirés | 6,2 cm RMSE |
| Écart maximal au raccord, sans marge puis avec 25 m | 17,0 cm puis 0 cm |

Sur une dalle fabriquée de 1 km² (10 millions de points, un processus) : 18 s et 1,4 Go à 1 m, 61 s et 3,2 Go à 0,5 m. À refaire chez vous avec `PYTHONPATH=. python scripts/banc_essai.py`.

## Limites

- Les arbres n'ont pas été comparés à un relevé de terrain. Le test utilise une forêt fabriquée de 50 arbres bien séparés, un cas plus facile qu'une vraie forêt.
- Arbustes et haies hautes sont comptés. Les espèces ne sont pas reconnues.
- Tout dépend du classement des points par l'IGN.
- La validation croisée mesure la cohérence interne, pas l'altitude absolue.

## Données

LiDAR HD © IGN, [Licence Ouverte 2.0](https://www.etalab.gouv.fr/licence-ouverte-open-licence/). L'extrait de `data/demo` vient des jeux de test du dépôt [IGNF/ign-pdal-tools](https://github.com/IGNF/ign-pdal-tools).
