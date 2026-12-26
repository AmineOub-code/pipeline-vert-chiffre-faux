# Pipeline vert, chiffre faux

Un pipeline de données peut finir sans erreur et livrer un chiffre faux. Sur de vraies ventes, une alerte posée sur le chiffre d'affaires (CA) ne voit un **CA compté deux fois** que **36 fois sur 100**.
Ce projet provoque 15 pannes silencieuses et mesure quels contrôles les voient, en combien de jours, avec combien de fausses alertes.

![Fichier livré deux fois : voyant vert, chiffre publié, vrai chiffre, écart, et les contrôles qui l'ont vu](docs/demo.png)

**Démo** : [à essayer en ligne](https://ao-qbykf8letw.vercel.app/#projet-pipeline), ou `demo/index.html`, un seul fichier à ouvrir dans un navigateur.

**En bref** : les contrôles simples voient 8 pannes sur 15 à chaque fois, presque sans fausse alerte. [Ce que je ferais en entreprise](#ce-que-je-ferais-en-entreprise) tient en quatre points.

Ce n'est pas un cas d'école : le jeu de données public utilisé ici contient lui-même la première panne. Ses deux onglets se recouvrent du 1er au 9 décembre 2010. Les additionner sans regarder compte 22 523 lignes deux fois, soit 377 488 £ de trop.

## Installer et lancer

```bash
git clone https://github.com/AmineOub-code/pipeline-vert-chiffre-faux && cd pipeline-vert-chiffre-faux
pip install -e ".[dev]"
python -m pipeline_vert evaluer        # 6 à 9 minutes sur 2 cœurs ; refait resultats/, la démo et le tableau ci-dessous
```

`evaluer --tirages 10` fait un essai rapide dans `resultats-essai/`, sans toucher aux résultats publiés. `construire` crée `entrepot.duckdb` pour explorer les tables en SQL. `pytest` lance les tests.

## Le pipeline

```
ventes_AAAA-MM-JJ.csv ──> brut_ventes ──> ventes ──> indicateurs_jour ──> tableau de bord
manifeste_AAAA-MM-JJ.csv                    ^
                          pays, taux de change
```

Le manifeste est le total de contrôle que la source envoie avec son fichier : nombre de lignes et montant. Le pipeline tient en quatre fichiers SQL dans [`sql/`](sql), exécutés par DuckDB. Chaque jour est effacé puis réécrit : on peut le rejouer sans créer de doublon. Un test le vérifie.

## Résultats

Un **tirage** est un jour de départ et une gravité choisis au hasard. Il y en a 100 par panne, de fin juillet 2010 à novembre 2011. Dix pannes durent et sont suivies 7 jours ouverts ; les cinq autres n'arrivent qu'une fois et n'ont qu'**un jour** pour être vues.

Les contrôles, du plus simple au plus compliqué :

- **Classiques** : champs remplis, clé unique, bornes, devise, pays présents dans le référentiel, taux de change récent. Ce que l'on écrit d'habitude dans dbt.
- **Internes** : le tableau de bord dit-il la même chose que le fichier reçu ? Aucune information à demander à la source.
- **Source** : le fichier reçu est-il celui que le manifeste annonce ?
- **Stat. CA** : écart du CA à la médiane des huit derniers mêmes jours de semaine. Seuil réglé pour une fausse alerte par mois.
- **Stat. CA + 3** : même réglage, partagé entre le CA et trois autres indicateurs : CA export, indice de prix, heure de la dernière commande.

<!-- tableau -->
| Panne | Jours suivis | Écart sur le CA, premier jour faux | Classiques | Internes | Source | Stat. CA | Stat. CA + 3 | Délai quand elle est vue |
|---|--:|--:|--:|--:|--:|--:|--:|--:|
| Fichier livré deux fois | 1 | +100 % | 100 % | 0 % | 100 % | 36 % | 22 % | jour même (100 cas sur 100) |
| Commandes renvoyées sous un nouveau numéro | 1 | +17 % | 0 % | 0 % | 0 % | 4 % | 2 % | jour même (2 cas sur 100) |
| Fichier coupé pendant le transfert | 1 | −24 % | 0 % | 0 % | 100 % | 6 % | 41 % | jour même (100 cas sur 100) |
| Extraction lancée avant la fin de journée | 7 | −23 % | 3 % | 0 % | 0 % | 25 % | 85 % | jour même (85 cas sur 100) |
| Fichier de la veille relu | 1 | −100 % | 100 % | 100 % | 100 % | 96 % | 96 % | jour même (100 cas sur 100) |
| Prix en centimes | 7 | +9900 % | 100 % | 0 % | 0 % | 100 % | 100 % | jour même (100 cas sur 100) |
| Prix TTC au lieu de HT | 7 | +20 % | 0 % | 0 % | 0 % | 14 % | 94 % | jour même (94 cas sur 100) |
| Heures dans un autre fuseau | 7 | −11 % | 0 % | 100 % | 0 % | 25 % | 94 % | jour même (100 cas sur 100) |
| Jointure qui perd des lignes | 7 | −2 % | 100 % | 100 % | 0 % | 1 % | 1 % | jour même (93 cas sur 93) |
| Jointure qui multiplie des lignes | 7 | +1 % | 100 % | 100 % | 0 % | 1 % | 0 % | jour même (94 cas sur 94) |
| Export facturé en euros, étiqueté livres | 7 | +2 % | 0 % | 0 % | 0 % | 0 % | 6 % | 0,5 j (6 cas sur 100) |
| Taux de change en retard | 7 | −0,1 % | 100 % | 0 % | 0 % | 1 % | 0 % | 3 j (100 cas sur 100) |
| Pays rempli par une valeur par défaut | 7 | 0 % (export faux) | 0 % | 0 % | 0 % | 0 % | 9 % | 2 j (9 cas sur 100) |
| Retours clients absents | 7 | +1 % | 0 % | 0 % | 0 % | 0 % | 0 % | — (0 cas sur 100) |
| Reprise d'un jour déjà publié | 1 | −8 % | 0 % | 0 % | 0 % | 1 % | 1 % | jour même (1 cas sur 93) |
| **Fausses alertes par mois** | | | 0,06 | 0,00 | 0,00 | 0,94 | 1,29 | |
| **Nombre en 17 mois** | | | 1 | 0 | 0 | 16 | 22 | |
<!-- /tableau -->

Pour lire ce tableau :

- Une alerte ne compte que si le même jour, **sans la panne**, le contrôle ne disait rien. C'est pourquoi la statistique n'atteint pas 100 % sur « Fichier de la veille relu » : certains jours, elle alertait déjà.
- « Fichier de la veille relu » fausse deux jours : le jour est vide, et la veille est comptée deux fois.
- Le délai part du premier jour où un chiffre est faux. Il est calculé sur les seuls cas vus, dont le nombre est entre parenthèses.
- Les tirages où la panne n'a changé aucun chiffre sont exclus. Exemple : le pays renommé n'a rien commandé de la semaine.
- Pire écart de la période, intervalles de confiance et autres réglages : [`resultats/`](resultats).

Ce que j'en retiens :

1. **Les contrôles simples font le gros du travail.** Sans statistique ni prévision, 8 pannes sur 15 sont vues à chaque fois, dont 6 par les tests classiques seuls. Comparer le tableau de bord au fichier ajoute le fuseau horaire. Le total de la source n'ajoute que le fichier coupé, mais rien d'autre ne le voit à coup sûr.
2. **Leur angle mort : la source qui se trompe.** Prix TTC, export en euros, retours absents : le fichier, son total et le tableau de bord concordent, et tous sont faux.
3. **Surveiller seulement le CA ne sert presque à rien ici.** Il s'écarte de sa prévision de plus de 28 % un jour sur deux. Le prix TTC, soit 20 % d'erreur, est vu 14 fois sur 100 avec le CA seul, et 94 fois sur 100 en ajoutant l'indice de prix.
4. **Ajouter des indicateurs a un prix.** Avec le même réglage (une fausse alerte par mois visée, 0,94 et 1,29 mesurées, soit 16 et 22 alertes en 17 mois), la détection du CA doublé passe de 36 à 22 %.
5. **Cinq pannes passent presque toujours** : commandes renvoyées sous un nouveau numéro, export en euros étiqueté livres, pays par défaut, retours absents, reprise qui change le passé. Il faudrait une règle écrite pour chacune.

## Réel et simulé

Réel : 1 044 848 lignes de ventes d'un vendeur en ligne britannique et les taux de change de la BCE. Simulé : les pannes, et les totaux que la source enverrait.

Ventes : **Daqing Chen, [Online Retail II](https://doi.org/10.24432/C5CG6D), UCI Machine Learning Repository, licence [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/deed.fr)**. Données modifiées ; la liste des changements est dans [`donnees/SOURCE.md`](donnees/SOURCE.md).

## Limites

- **Zéro fausse alerte pour le total de la source est trop beau.** Mes manifestes sont parfaits. Dans une entreprise, des corrections tardives créent des écarts normaux et il faut une tolérance.
- **Peu de commandes.** Environ 65 par jour, donc beaucoup de bruit. Avec de gros volumes, la statistique ferait sans doute mieux ; je ne l'ai pas mesuré.
- **J'ai écrit les pannes et les contrôles.** J'ai choisi l'indice de prix et l'heure de la dernière commande en sachant ce que je cherchais. Une panne imprévue serait moins bien vue. La mise au point a utilisé d'autres tirages que la mesure, mais les mêmes ventes.
- **Les intervalles de confiance sont trop étroits.** Les 100 jours de départ sont tous différents, mais les périodes de 7 jours se chevauchent.
- **La statistique s'habitue.** Une erreur qui dure entre dans l'historique et relève le seuil : l'alerte peut s'éteindre après deux jours alors que le chiffre reste faux.
- **11 814 lignes du jeu d'origine sont identiques à une autre** (0,3 % du montant). Vraies répétitions ou doublons, rien ne permet de le dire. Je les garde.
- Un jour où aucun fichier n'arrive n'est pas étudié.

## Ce que je ferais en entreprise

- **Commencer par le moins cher.** Les tests classiques et deux comparaisons entre le fichier et le tableau de bord, qui ne demandent rien à personne. Ensuite, demander un total de contrôle à la source. La statistique en dernier, sur un indicateur stable comme un indice de prix.
- **Bloquer ou prévenir.** Clé en double ou total différent : on ne publie pas. Écart statistique : on publie avec une mention « à vérifier », car une partie de ces alertes sont fausses.
- **Un responsable par alerte.** L'équipe data pour les jointures et les reprises, l'équipe de la source pour les prix, les pays et les retours. Une alerte sans nom finit ignorée.
- **Une règle après chaque incident.** Exemples : aucun retour deux jours de suite, un chiffre déjà publié qui change de plus de 1 %.

## Code

| | |
|---|---|
| [`sql/`](sql) | le pipeline et les trois niveaux de contrôles simples |
| [`pipeline_vert/pannes.py`](pipeline_vert/pannes.py) | les 15 pannes, une requête chacune |
| [`pipeline_vert/controles.py`](pipeline_vert/controles.py) | la détection statistique |
| [`pipeline_vert/evaluation.py`](pipeline_vert/evaluation.py) | les tirages et les mesures |

Développé avec des assistants IA ; les choix, les mesures et les limites sont expliqués ci-dessus. Licence MIT pour le code, CC BY 4.0 pour les ventes ([`donnees/LICENSE`](donnees/LICENSE)).
