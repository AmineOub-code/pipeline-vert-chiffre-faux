"""Les contrôles, lancés après chaque passage du pipeline."""

import datetime as dt
import math

import duckdb
import numpy as np

from pipeline_vert.pipeline import SQL

# Trois niveaux de contrôles simples, un fichier SQL chacun.
SIMPLES = {
    "classique": "10_controles_classiques",
    "interne": "11_comparaisons_internes",
    "source": "12_total_de_la_source",
}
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
    lignes = con.execute(SQL[SIMPLES[niveau]]).fetchall()
    return {nom: detail for nom, ok, detail in lignes if ok is not True}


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
    Un indicateur absent est une alerte : son écart est infini.

    Renvoie, par variante, les budgets pour lesquels le jour déclenche une alerte ; par budget,
    l'indicateur en cause et l'intervalle attendu pour le CA surveillé seul.
    """
    lignes = con.execute(
        f"""select jour, {", ".join(SURVEILLES)} from indicateurs_jour
            where jour = $jour or (jour < $jour and jour in (select jour from manifeste))
            order by jour desc limit {SEMAINES * 9}""",
        {"jour": jour},
    ).fetchall()
    if not lignes or lignes[0][0] != jour:
        lignes.insert(0, (jour, *[None] * len(SURVEILLES)))
    dates = [ligne[0] for ligne in lignes]
    valeurs = transformer(np.array([ligne[1:] for ligne in lignes], dtype=float))
    absents = np.isnan(valeurs[0])

    memes = [i for i in range(1, len(dates)) if dates[i].weekday() == jour.weekday()][:SEMAINES]
    passe = con.execute(
        f"select residus from residus where jour < ? order by jour desc limit {MEMOIRE[1]}", [jour]
    ).fetchall()
    if len(memes) >= 3:
        prevus = np.nanmedian(valeurs[memes], axis=0)
        residus = np.where(absents, 0.0, np.nan_to_num(valeurs[0] - prevus))
        con.execute("delete from residus where jour = ?", [jour])
        con.execute("insert into residus values (?, ?)", [jour, residus.tolist()])

    n = len(passe)
    if len(memes) < 3 or n < MEMOIRE[0]:  # pas assez d'historique pour un seuil
        alertes = {
            nom: list(BUDGETS) if any(absents[f].any() for f in familles) else []
            for nom, familles in VARIANTES.items()
        }
        return {"alertes": alertes, "causes": {}, "intervalles_ca": {}}

    histoire = np.abs(np.array([r for (r,) in passe]))
    echelle = np.maximum(1.4826 * np.median(histoire, axis=0), PLANCHER)
    ecarts = np.where(absents, np.inf, np.abs(residus) / echelle)

    def seuil(famille: list[int], budget: float) -> float:
        anciens = np.sort((histoire[:, famille] / echelle[famille]).max(axis=1))
        rang = math.ceil((n + 1) * (1 - budget / JOURS_PAR_MOIS))
        return float(anciens[min(n, rang) - 1])

    alertes, causes, intervalles = {nom: [] for nom in VARIANTES}, {}, {}
    for budget in BUDGETS:
        for nom, familles in VARIANTES.items():
            franchies = [f for f in familles if ecarts[f].max() > seuil(f, budget / len(familles))]
            if franchies:
                alertes[nom].append(budget)
                if nom == "ca_et_techniques":
                    famille = franchies[0]
                    causes[str(budget)] = SURVEILLES[famille[int(np.argmax(ecarts[famille]))]]
        marge = seuil([0], budget) * echelle[0]
        intervalles[str(budget)] = [float(np.exp(prevus[0] + signe * marge)) for signe in (-1, 1)]
    return {
        "alertes": alertes,
        "causes": causes,
        "intervalles_ca": intervalles,
        "prevu_ca": float(np.exp(prevus[0])),
    }


def controler(con: duckdb.DuckDBPyConnection, jour: dt.date) -> dict:
    controles = {niveau: controles_sql(con, niveau) for niveau in SIMPLES}
    return controles | {"statistique": controle_statistique(con, jour)}
