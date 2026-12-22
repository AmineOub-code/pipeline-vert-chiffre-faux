"""Les quinze pannes silencieuses.

Chaque panne est une requête SQL appliquée à l'extraction du jour (table `extrait`) :
- étage « source » : avant le total de contrôle, qui est donc faux lui aussi ;
- étage « transport » : après le total de contrôle, qui reste juste ;
- étage « référentiel » : les ventes sont intactes, une table de référence change.
"""

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

EXPORT = ["EIRE", "Germany", "France", "Netherlands", "Spain"]
RENOMMES = {
    "EIRE": "Ireland",
    "Germany": "DE",
    "France": "FR",
    "Netherlands": "The Netherlands",
    "Spain": "ES",
}


def rien(_: np.random.Generator) -> dict:
    return {}


def pays_export(rng: np.random.Generator) -> dict:
    return {"pays": str(rng.choice(EXPORT))}


def pays_renomme(rng: np.random.Generator) -> dict:
    pays = pays_export(rng)["pays"]
    return {"pays": pays, "nouveau": RENOMMES[pays]}


def entre(nom: str, mini: float, maxi: float) -> Callable[[np.random.Generator], dict]:
    """Tire un paramètre au hasard entre deux bornes (arrondi au centième)."""
    return lambda rng: {nom: round(float(rng.uniform(mini, maxi)), 2)}


@dataclass(frozen=True)
class Panne:
    code: str
    titre: str
    explication: str
    etage: str
    durable: bool  # True : dure jusqu'à ce que quelqu'un la voie ; False : un seul passage
    sql: str
    tirer: Callable[[np.random.Generator], dict] = rien
    reglage: str = ""  # phrase affichée dans la démo ; « perdu » = 1 - part gardée

    def decrire(self, parametres: dict) -> str:
        """Dit en français ce que le tirage a donné."""
        valeurs = dict(parametres)
        if "part" in valeurs:
            valeurs["perdu"] = 1 - valeurs["part"]
        return self.reglage.format(**valeurs).replace("%", " %")


# Sous-ensemble de factures, stable pour une graine donnée.
TIRAGE = "hash(facture || '-{graine}') % 10000 < 10000 * {part}"

PANNES = [
    Panne(
        "doublon_reprise",
        "Fichier livré deux fois",
        "Le transfert est relancé après une coupure et dépose un second fichier : tout est lu deux fois.",
        "transport",
        False,
        "copie",  # traité par depot.deposer : un second fichier est écrit
    ),
    Panne(
        "commandes_rejouees",
        "Commandes renvoyées sous un nouveau numéro",
        "Le site rejoue une partie des commandes après un délai dépassé et leur donne un nouveau numéro.",
        "source",
        False,
        f"""select * from extrait union all
            select * replace ('R' || facture as facture) from extrait
            where facture not like 'C%' and {TIRAGE}""",
        entre("part", 0.05, 0.30),
        "{part:.0%} des commandes renvoyées",
    ),
    Panne(
        "transfert_coupe",
        "Fichier coupé pendant le transfert",
        "La connexion tombe : les dernières lignes du fichier manquent, sans message d'erreur.",
        "transport",
        False,
        """select * exclude (rang) from (
               select *, percent_rank() over (order by horodatage, facture, ligne) as rang from extrait
           ) where rang <= {part}""",
        entre("part", 0.40, 0.95),
        "{perdu:.0%} des lignes perdues",
    ),
    Panne(
        "extraction_trop_tot",
        "Extraction lancée avant la fin de journée",
        "L'heure du traitement a été avancée : les commandes de fin de journée ne sont jamais lues.",
        "source",
        True,
        "select * from extrait where hour(horodatage) < {heure}",
        lambda rng: {"heure": int(rng.integers(13, 18))},
        "extraction à {heure} h",
    ),
    Panne(
        "fichier_veille",
        "Fichier de la veille relu",
        "Le fichier du jour est en retard : le traitement prend le dernier disponible, celui de la veille.",
        "transport",
        False,
        """select {colonnes} from source
           where jour = (select max(jour) from source where jour < '{jour}')""",
    ),
    Panne(
        "prix_centimes",
        "Prix en centimes",
        "Une mise à jour du logiciel de caisse exporte les prix en pence au lieu de livres.",
        "source",
        True,
        "select * replace (prix * 100 as prix) from extrait",
    ),
    Panne(
        "prix_ttc",
        "Prix TTC au lieu de HT",
        "La source envoie maintenant les prix taxe comprise (17,5 % en 2010, 20 % en 2011 au Royaume-Uni).",
        "source",
        True,
        """select * replace (
               round(prix * case when horodatage < '2011-01-04' then 1.175 else 1.2 end, 2) as prix
           ) from extrait""",
    ),
    Panne(
        "fuseau_horaire",
        "Heures dans un autre fuseau",
        "Le serveur source est déplacé en Asie : les commandes de l'après-midi passent au lendemain.",
        "source",
        True,
        "select * replace (horodatage + interval {decalage} hour as horodatage) from extrait",
        lambda rng: {"decalage": int(rng.integers(7, 10))},
        "horloge en avance de {decalage} h",
    ),
    Panne(
        "jointure_perte",
        "Jointure qui perd des lignes",
        "La source renomme un pays ; il n'existe plus dans le référentiel et la jointure écarte ses ventes.",
        "source",
        True,
        """select * replace (case when pays = '{pays}' then '{nouveau}' else pays end as pays)
           from extrait""",
        pays_renomme,
        "« {pays} » devient « {nouveau} »",
    ),
    Panne(
        "jointure_multiplie",
        "Jointure qui multiplie des lignes",
        "Un pays a deux versions dans le référentiel : chacune de ses ventes est comptée deux fois.",
        "référentiel",
        True,
        "insert into ref_pays values ('{pays}', 'Zone euro')",
        pays_export,
        "« {pays} » est en double",
    ),
    Panne(
        "devise_melangee",
        "Export facturé en euros, étiqueté livres",
        "Les commandes export arrivent déjà en euros mais la colonne devise dit toujours GBP.",
        "source",
        True,
        """select e.* replace (
               case when pays = 'United Kingdom' then prix else round(prix * eur_pour_1_gbp, 2) end as prix
           ) from extrait e asof join ref_taux t on e.horodatage::date >= t.jour""",
    ),
    Panne(
        "taux_fige",
        "Taux de change en retard",
        "La source des taux ne se met plus à jour : le dernier taux connu est réutilisé chaque jour.",
        "référentiel",
        True,
        "delete from ref_taux where jour >= '{jour}'",
    ),
    Panne(
        "pays_par_defaut",
        "Pays rempli par une valeur par défaut",
        "Le service d'adresse ne répond plus : une partie des ventes export est notée « United Kingdom ».",
        "source",
        True,
        f"select * replace (case when {TIRAGE} then 'United Kingdom' else pays end as pays) from extrait",
        entre("part", 0.20, 1.0),
        "{part:.0%} des ventes export touchées",
    ),
    Panne(
        "retours_perdus",
        "Retours clients absents",
        "Un filtre ajouté à la source écarte les avoirs : le chiffre d'affaires net devient un brut.",
        "source",
        True,
        "select * from extrait where facture not like 'C%'",
    ),
    Panne(
        "reprise_purgee",
        "Reprise d'un jour déjà publié",
        "Un ancien jour est rejoué alors que la source a purgé une partie des commandes : le passé change.",
        "source",
        False,
        f"select * from extrait where not ({TIRAGE})",
        entre("part", 0.03, 0.15),
        "{part:.0%} des commandes purgées",
    ),
]
PAR_CODE = {p.code: p for p in PANNES}
RECUL_REPRISE = 20  # reprise_purgee rejoue le 20e jour ouvert avant le jour courant
