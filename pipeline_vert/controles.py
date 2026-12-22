"""Les trois niveaux de contrôle, lancés après chaque passage du pipeline."""

import datetime as dt
import math

import duckdb
import numpy as np

from pipeline_vert.pipeline import SQL

PUBLIES = ["ca_eur", "commandes", "panier_eur", "part_export"]
SURVEILLES = ["ca_eur", "ca_export_eur", "indice_prix", "derniere_heure"]
EN_LOG = np.array([True, True, True, False])
# Écart type minimal : sans lui, un indicateur presque constant alerterait pour un rien.
PLANCHER = np.array([0.05, 0.05, 0.01, 0.25])
# Deux variantes à budget de fausses alertes égal. Dans la seconde, le budget est partagé en deux :
# une moitié pour le CA, l'autre pour les trois indicateurs techniques réunis.
VARIANTES = {"ca_seul": [[0]], "ca_et_techniques": [[0], [1, 2, 3]]}

SEMAINES = 8  # prévision = médiane des 8 derniers mêmes jours de semaine
MEMOIRE = (120, 200)  # jours ouverts servant à régler le seuil : minimum, maximum
JOURS_PAR_MOIS = 25  # jours ouverts par mois dans ces données
BUDGETS = [0.5, 1.0, 2.0, 4.0]  # fausses alertes acceptées par mois
BUDGET = 1.0


def calibrer_bornes(con: duckdb.DuckDBPyConnection) -> None:
    """Bornes fixes du niveau 1 : le double du maximum (et la moitié du minimum) déjà vus."""
    con.execute(
        """create or replace table bornes as
           with j as (select count(*) as n from ventes group by jour_fichier)
           select 2 * max(prix) as prix_max, 2 * max(abs(quantite)) as quantite_max,
                  (select min(n) / 2 from j) as lignes_min, (select 2 * max(n) from j) as lignes_max
           from ventes"""
    )


def controles_sql(con: duckdb.DuckDBPyConnection, niveau: str) -> dict[str, str]:
    """Renvoie les contrôles en échec : {nom: détail}. Le jour est celui de `executer`."""
    lignes = con.execute(SQL[niveau]).fetchall()
    return {nom: detail for nom, ok, detail in lignes if not ok}


def transformer(valeurs: np.ndarray) -> np.ndarray:
    """Logarithme pour les montants et les prix : un écart devient un pourcentage."""
    plancher = np.array([1.0, 1.0, 1e-6, 0.0])  # un CA net peut être nul ou négatif
    return np.where(EN_LOG, np.log(np.maximum(valeurs, np.maximum(plancher, 1e-6))), valeurs)


def creer_table_residus(con: duckdb.DuckDBPyConnection) -> None:
    con.execute("create table residus (jour date, residus double[])")


def controle_statistique(con: duckdb.DuckDBPyConnection, jour: dt.date) -> dict:
    """Compare les indicateurs du jour à leur prévision.

    Chaque écart est divisé par l'écart habituel de l'indicateur. Le seuil est un quantile des
    écarts passés (prédiction conforme) : on choisit un nombre de fausses alertes par mois.
    Renvoie, par variante, les budgets pour lesquels le jour déclenche une alerte.
    """
    lignes = con.execute(
        f"""select jour, {", ".join(SURVEILLES)} from indicateurs_jour
            where jour <= ? and jour in (select jour from manifeste)
            order by jour desc limit {SEMAINES * 9}""",
        [jour],
    ).fetchall()
    if not lignes or lignes[0][0] != jour:  # aucun chiffre pour ce jour : c'est une alerte
        return {"alertes": {v: list(BUDGETS) for v in VARIANTES}, "pire": "ca_eur"}

    dates = [ligne[0] for ligne in lignes]
    valeurs = transformer(np.array([ligne[1:] for ligne in lignes], dtype=float))
    memes = [i for i in range(1, len(dates)) if dates[i].weekday() == jour.weekday()][:SEMAINES]
    aucune = {"alertes": {v: [] for v in VARIANTES}, "pire": None}
    if len(memes) < 3:
        return aucune
    prevus = np.nanmedian(valeurs[memes], axis=0)
    residus = np.nan_to_num(valeurs[0] - prevus)

    passe = con.execute(
        f"select residus from residus where jour < ? order by jour desc limit {MEMOIRE[1]}", [jour]
    ).fetchall()
    con.execute("delete from residus where jour = ?", [jour])
    con.execute("insert into residus values (?, ?)", [jour, residus.tolist()])
    n = len(passe)
    if n < MEMOIRE[0]:
        return aucune

    histoire = np.abs(np.array([r for (r,) in passe]))
    echelle = np.maximum(1.4826 * np.median(histoire, axis=0), PLANCHER)
    ecarts = np.abs(residus) / echelle

    def seuil(famille: list[int], budget: float) -> float:
        anciens = np.sort((histoire[:, famille] / echelle[famille]).max(axis=1))
        rang = math.ceil((n + 1) * (1 - budget / JOURS_PAR_MOIS))
        return float(anciens[min(n, rang) - 1])

    alertes = {
        nom: [
            b
            for b in BUDGETS
            if any(ecarts[f].max() > seuil(f, b / len(familles)) for f in familles)
        ]
        for nom, familles in VARIANTES.items()
    }
    demi = seuil([0], BUDGET) * echelle[0]
    return {
        "alertes": alertes,
        "pire": SURVEILLES[int(np.argmax(ecarts))],
        "prevu_ca": float(np.exp(prevus[0])),
        "intervalle_ca": [float(np.exp(prevus[0] - demi)), float(np.exp(prevus[0] + demi))],
    }


def controler(con: duckdb.DuckDBPyConnection, jour: dt.date) -> dict:
    return {
        "classique": controles_sql(con, "10_controles_classiques"),
        "reconciliation": controles_sql(con, "11_controles_reconciliation"),
        "statistique": controle_statistique(con, jour),
    }
