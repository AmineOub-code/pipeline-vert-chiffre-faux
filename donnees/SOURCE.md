# D'où viennent ces données

| Fichier | Origine | Réel ou ajouté |
|---|---|---|
| `ventes.parquet` | Chen, D. (2012). *Online Retail II* [jeu de données]. UCI Machine Learning Repository. [doi.org/10.24432/C5CG6D](https://doi.org/10.24432/C5CG6D), licence [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/deed.fr) | réel : ventes d'un grossiste de cadeaux britannique, du 1er décembre 2009 au 9 décembre 2011 |
| `taux_gbp_eur.csv` | Taux de référence quotidiens de la Banque centrale européenne, lus dans le paquet PyPI `CurrencyConverter` et inversés | réel |
| `pays.csv` | Rangement des 43 pays du jeu en trois zones, fait à la main | ajouté |

Modifications apportées au jeu UCI (la licence demande de les signaler) :

- les 22 523 lignes du 1er au 9 décembre 2010 présentes dans les **deux** onglets du classeur ne sont gardées qu'une fois ;
- le libellé des produits et l'identifiant client sont retirés ;
- un numéro de ligne est ajouté dans chaque facture, dans l'ordre du classeur, pour avoir une clé unique ;
- le tout est converti en Parquet.

Les totaux de contrôle (manifestes) et les pannes sont **simulés** : le jeu d'origine n'en contient pas.

Pour refaire ces fichiers : `scripts/preparer_donnees.py`.
