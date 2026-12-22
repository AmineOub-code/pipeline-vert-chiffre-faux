# Pipeline vert, chiffre faux

Un pipeline de données peut finir sans erreur et livrer un chiffre faux : fichier lu deux fois, prix passés en TTC, pays disparu d'une jointure.
Aucun voyant ne s'allume, et c'est souvent le client qui s'en aperçoit.
Ce projet provoque 15 pannes de ce type sur de vraies ventes et mesure quels contrôles les voient, en combien de jours, et avec combien de fausses alertes.

![La démo : le tableau de bord vert, le vrai chiffre, et les contrôles qui ont réagi](docs/demo.png)

**Démo** : ouvrir `demo/index.html` dans un navigateur (un seul fichier, sans installation).

Le jeu de données public utilisé contient lui-même la première panne : ses deux onglets se recouvrent du 1er au 9 décembre 2010. Les additionner sans regarder compte 22 523 lignes deux fois, soit 377 488 £ de trop.

## Installer et lancer

```bash
git clone https://github.com/AmineOub-code/pipeline-vert-chiffre-faux && cd pipeline-vert-chiffre-faux
pip install -e ".[dev]"
python -m pipeline_vert evaluer        # environ 6 minutes sur 2 cœurs ; refait resultats/, la démo et le tableau ci-dessous
```

`python -m pipeline_vert construire` crée `entrepot.duckdb` pour explorer les tables en SQL. `pytest` lance les tests.

## Le pipeline

```
ventes_AAAA-MM-JJ.csv ──> brut_ventes ──> ventes ──> indicateurs_jour ──> tableau de bord
manifeste (total de contrôle)               ^
                          pays, taux de change
```

Quatre fichiers SQL dans [`sql/`](sql), exécutés par DuckDB. Chaque jour est effacé puis réécrit : on peut le rejouer sans créer de doublon. Un test le vérifie.

## Résultats

Part des pannes vues en 7 jours ouverts au plus, sur 100 tirages par panne (jour de départ et gravité au hasard, de juillet 2010 à novembre 2011). La statistique est réglée pour une fausse alerte par mois.

- **Classiques** : champs non nuls, clé unique, bornes, devise, fraîcheur du taux de change.
- **Réconciliation** : nombre de lignes et montant comparés au total annoncé par la source, pays absents du référentiel.
- **Statistique** : écart à la médiane des huit derniers mêmes jours de semaine, sur le CA seul, puis sur le CA et trois indicateurs (CA export, indice de prix, heure de la dernière commande).

<!-- tableau -->
| Panne | Erreur médiane sur le CA | Classiques | Réconciliation | Statistique, CA seul | Statistique, CA + 3 | Délai médian, ensemble |
|---|--:|--:|--:|--:|--:|--:|
| Fichier livré deux fois | +100 % | 100 % | 100 % | 29 % | 16 % | jour même |
| Commandes renvoyées sous un nouveau numéro | +15 % | 0 % | 0 % | 4 % | 3 % | non détectée |
| Fichier coupé pendant le transfert | −25 % | 0 % | 100 % | 10 % | 36 % | jour même |
| Extraction lancée avant la fin de journée | −43 % | 0 % | 0 % | 24 % | 83 % | 1 j |
| Fichier de la veille relu | −100 % | 100 % | 100 % | 97 % | 95 % | jour même |
| Prix en centimes | +9900 % | 100 % | 0 % | 100 % | 100 % | jour même |
| Prix TTC au lieu de HT | +20 % | 0 % | 0 % | 21 % | 89 % | jour même |
| Heures dans un autre fuseau | +17 % | 0 % | 100 % | 9 % | 90 % | jour même |
| Jointure qui perd des lignes | −7 % | 0 % | 100 % | 0 % | 0 % | jour même |
| Jointure qui multiplie des lignes | +6 % | 100 % | 100 % | 1 % | 0 % | jour même |
| Export facturé en euros, étiqueté livres | +5 % | 0 % | 0 % | 0 % | 1 % | non détectée |
| Taux de change en retard | −0,5 % | 100 % | 0 % | 0 % | 0 % | 3 j |
| Pays rempli par une valeur par défaut | 0 % (export faux) | 0 % | 0 % | 0 % | 9 % | 1 j |
| Retours clients absents | +6 % | 0 % | 0 % | 0 % | 0 % | non détectée |
| Reprise d'un jour déjà publié | −7 % | 0 % | 0 % | 2 % | 0 % | non détectée |
| **Fausses alertes par mois** | | 0,06 | 0,00 | 0,94 | 1,29 | |
<!-- /tableau -->

« Non détectée » : vue moins de 5 fois sur 100. Une alerte ne compte que si le même jour, sans la panne, le contrôle ne disait rien. Les tirages où la panne n'a changé aucun chiffre (le pays renommé n'a rien commandé de la semaine) sont exclus et comptés (il en reste 89 à 100 par panne) dans [`resultats/detection.csv`](resultats/detection.csv). Intervalles de confiance et autres réglages : [`resultats/resume.json`](resultats/resume.json).

Ce que j'en retiens :

1. **La réconciliation est le contrôle le plus rentable, mais elle a un angle mort.** Elle voit à chaque fois les 6 pannes qui perdent, répètent ou déplacent des lignes entre le fichier et le tableau de bord. Si la source se trompe de prix, de devise ou de pays, son total de contrôle est faux aussi, et tout concorde.
2. **Surveiller seulement le chiffre d'affaires ne sert presque à rien ici.** L'activité varie tellement (28 % d'écart médian entre le CA et sa prévision) qu'un CA doublé n'est vu que 29 fois sur 100. Un indice de prix voit la TVA ajoutée 89 fois sur 100, contre 21 avec le CA seul.
3. **Ajouter des indicateurs a un prix.** À nombre de fausses alertes égal, chaque indicateur de plus rend les autres moins sensibles : la détection du CA doublé tombe de 29 à 16 %.
4. **Cinq pannes passent presque toujours** : commandes renvoyées sous un nouveau numéro, export en euros étiqueté livres, pays par défaut, retours absents, reprise qui change le passé. Il faudrait une règle écrite pour chacune.

## Réel et simulé

Réel : 1 044 848 lignes de ventes d'un grossiste britannique ([UCI Online Retail II](https://doi.org/10.24432/C5CG6D), CC BY 4.0) et les taux de la BCE. Simulé : les pannes, et les totaux de contrôle que la source enverrait. Détail dans [`donnees/SOURCE.md`](donnees/SOURCE.md).

## Limites

- **Zéro fausse alerte en réconciliation est trop beau.** Mes totaux de contrôle sont parfaits. Dans une entreprise, des corrections tardives créent des écarts normaux et il faut une tolérance.
- **Une petite entreprise.** Environ 65 commandes par jour, donc beaucoup de bruit. Avec de gros volumes, la statistique ferait sans doute mieux ; je ne l'ai pas mesuré.
- **J'ai écrit les pannes et les contrôles.** J'ai choisi l'indice de prix et l'heure de la dernière commande en sachant ce que je cherchais. Une panne imprévue serait moins bien vue. La mise au point a utilisé d'autres tirages que la mesure, mais les mêmes ventes.
- **La statistique s'habitue.** Une erreur qui dure entre dans l'historique et relève le seuil : l'alerte peut s'éteindre après deux jours alors que le chiffre reste faux.
- Un jour sans aucun fichier n'est pas étudié : ce cas n'est pas silencieux si l'on surveille l'arrivée des fichiers.

## Ce que je ferais en entreprise

- **Bloquer ou prévenir.** Clé en double ou total différent de la source : on ne publie pas. Écart statistique : on publie avec une mention « à vérifier », car une partie de ces alertes sont fausses.
- **Un responsable par alerte.** L'équipe data pour les jointures et les reprises, l'équipe de la source pour les prix, les pays et les retours. Une alerte sans nom finit ignorée.
- **Commencer par le moins cher.** Un total de contrôle demandé à la source et cinq requêtes SQL voient 6 pannes sur 15 à chaque fois, sans réglage ni prévision.
- **Une règle après chaque incident.** Exemples : aucun retour deux jours de suite, un chiffre déjà publié qui change de plus de 1 %.

## Code

| | |
|---|---|
| [`sql/`](sql) | le pipeline et les deux premiers niveaux de contrôle |
| [`pipeline_vert/pannes.py`](pipeline_vert/pannes.py) | les 15 pannes, une requête chacune |
| [`pipeline_vert/controles.py`](pipeline_vert/controles.py) | la détection statistique |
| [`pipeline_vert/evaluation.py`](pipeline_vert/evaluation.py) | les tirages et les mesures |

Développé avec des assistants IA ; les choix, les mesures et les limites sont expliqués ci-dessus. Licence MIT pour le code, CC BY 4.0 pour les ventes.
