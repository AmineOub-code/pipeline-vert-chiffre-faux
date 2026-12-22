"""Mesure : 15 pannes x N tirages (jour de départ et gravité au hasard), 7 jours ouverts suivis.

Le contrefactuel est exact : chaque épisode part de l'entrepôt sain de la veille, tourne dans une
transaction, puis est annulé. Une alerte ne compte que si le même jour sain n'alertait pas.
"""

import datetime as dt
import math
import tempfile
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

from pipeline_vert import controles as ctl
from pipeline_vert.pannes import PANNES, PAR_CODE, RECUL_REPRISE
from pipeline_vert.pipeline import deposer, executer, jours_ouverts, ouvrir

DEBUT = dt.date(2010, 7, 1)  # avant : réglage des bornes et des seuils
FIN = dt.date(2011, 11, 30)
HORIZON = 7
TIRAGES = 100  # nombre de tirages des résultats publiés
NIVEAUX = [*ctl.SIMPLES, "statistique_ca", "statistique", "ensemble"]
PREMIERE_GRAINE = 1000  # les graines 0 à 99 ont servi à la mise au point


def tirer_episodes(jours: list[dt.date], tirages: int) -> list[dict]:
    """Mêmes jours de départ pour toutes les pannes ; gravité propre à chaque panne.

    Les jours sont tirés sans remise. Les premiers sont laissés de côté pour que le jour rejoué
    par `reprise_purgee`, vingt jours plus tôt, soit lui aussi dans la période évaluée.
    """
    jours = [j for j in jours if j <= FIN]
    premier = next(i for i, j in enumerate(jours) if j >= DEBUT) + RECUL_REPRISE
    possibles = np.arange(premier, len(jours) - HORIZON + 1)
    departs = np.random.default_rng(PREMIERE_GRAINE).choice(possibles, tirages, replace=False)
    return [
        {
            "panne": panne.code,
            "graine": PREMIERE_GRAINE + n,
            "depart": int(depart),
            "parametres": panne.tirer(np.random.default_rng([PREMIERE_GRAINE + n, rang]))
            | {"graine": PREMIERE_GRAINE + n},
        }
        for n, depart in enumerate(departs)
        for rang, panne in enumerate(PANNES)
    ]


def lire_indicateurs(con, jour: dt.date) -> dict | None:
    colonnes = ", ".join(ctl.PUBLIES)
    ligne = con.execute(
        f"select {colonnes} from indicateurs_jour where jour = ?", [jour]
    ).fetchone()
    return dict(zip(ctl.PUBLIES, ligne, strict=True)) if ligne else None


def jouer_episode(con, jours: list[dt.date], episode: dict, depot: Path) -> list[dict]:
    """Joue une panne dans une transaction annulée à la fin. Renvoie un relevé par jour."""
    panne, depart = PAR_CODE[episode["panne"]], episode["depart"]
    if panne.code == "reprise_purgee":
        a_traiter = [depart - RECUL_REPRISE]
    else:
        a_traiter = list(range(depart, depart + (HORIZON if panne.durable else 1)))
    releves = []
    con.execute("begin transaction")
    try:
        if panne.etage == "référentiel":
            con.execute(panne.sql.format(jour=jours[depart], **episode["parametres"]))
        for i in a_traiter:
            deposer(con, jours[i], depot, panne, episode["parametres"])
            executer(con, jours[i], depot)
            # un fichier peut aussi changer un jour déjà publié (fichier de la veille relu)
            avant = con.execute(
                "select distinct jour from jours_touches where jour < ? order by jour", [jours[i]]
            ).fetchall()
            releves.append(
                {
                    "jour": jours[i],
                    "publie": lire_indicateurs(con, jours[i]),
                    "autres": {j: lire_indicateurs(con, j) for (j,) in avant},
                    "controles": ctl.controler(con, jours[i]),
                }
            )
    finally:
        con.execute("rollback")
    return releves


def travailler(episodes: list[dict]) -> tuple[dict, list[dict]]:
    """Rejoue tout l'historique sain ; insère chaque épisode juste avant son jour de départ."""
    con = ouvrir()
    ctl.creer_table_residus(con)
    jours = jours_ouverts(con)
    par_depart = defaultdict(list)
    for episode in episodes:
        par_depart[episode["depart"]].append(episode)
    sains = {}
    with tempfile.TemporaryDirectory() as dossier:
        depot = Path(dossier)
        for i, jour in enumerate(jours):
            if jour > FIN:
                break
            if jour >= DEBUT and jours[i - 1] < DEBUT:
                ctl.calibrer_bornes(con)
            for episode in par_depart[i]:
                episode["releves"] = jouer_episode(con, jours, episode, depot)
            deposer(con, jour, depot)
            executer(con, jour, depot)
            if jour < DEBUT:
                ctl.controle_statistique(con, jour)
                sains[jour] = {"publie": lire_indicateurs(con, jour)}
            else:
                sains[jour] = {
                    "publie": lire_indicateurs(con, jour),
                    "controles": ctl.controler(con, jour),
                }
    return sains, episodes


def alertes(controles: dict, budget: float = ctl.BUDGET) -> dict[str, bool]:
    """Réduit le détail des contrôles à une réponse par niveau."""
    stat = controles["statistique"]["alertes"]
    reponse = {n: bool(controles[n]) for n in ctl.SIMPLES}
    reponse["statistique_ca"] = budget in stat["ca_seul"]
    reponse["statistique"] = budget in stat["ca_et_techniques"]
    reponse["ensemble"] = reponse["statistique"] or any(reponse[n] for n in ctl.SIMPLES)
    return reponse


def nouvelles_alertes(releve: dict, sain: dict, budget: float = ctl.BUDGET) -> dict[str, bool]:
    """Alertes dues à la panne : le même jour, sans panne, le niveau ne disait rien.

    Pour les contrôles simples, on compare contrôle par contrôle.
    """
    avec, sans = alertes(releve["controles"], budget), alertes(sain["controles"], budget)
    reponse = {
        n: bool(set(releve["controles"][n]) - set(sain["controles"][n])) for n in ctl.SIMPLES
    }
    for n in ("statistique_ca", "statistique"):
        reponse[n] = avec[n] and not sans[n]
    reponse["ensemble"] = reponse["statistique"] or any(reponse[n] for n in ctl.SIMPLES)
    return reponse


def ecart(publie: dict | None, vrai: dict, nom: str) -> float:
    """Écart du chiffre publié : relatif pour le CA, en points pour la part export."""
    valeur = publie[nom] if publie else 0.0
    return valeur - vrai[nom] if nom == "part_export" else valeur / vrai[nom] - 1


def premier_jour_faux(episode: dict, sains: dict) -> int | None:
    """Rang du premier jour où un chiffre publié est faux ; None si la panne n'a rien changé."""
    for k, r in enumerate(episode["releves"]):
        vrai = sains[r["jour"]]["publie"]
        if r["publie"] is None or any(
            not math.isclose(r["publie"][n], vrai[n], rel_tol=1e-6) for n in ctl.PUBLIES
        ):
            return k
    return None


def wilson(k: int, n: int) -> tuple[float, float]:
    """Intervalle de confiance à 95 % d'une proportion."""
    z, p = 1.96, k / n
    centre, marge = p + z * z / (2 * n), z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return (centre - marge) / (1 + z * z / n), (centre + marge) / (1 + z * z / n)


def mesurer(episodes: list[dict], sains: dict, niveau: str, budget: float) -> dict:
    """Part des pannes vues, et délai compté depuis le premier jour où un chiffre est faux."""
    delais = []
    for e in episodes:
        rangs = (
            k
            for k, r in enumerate(e["releves"])
            if nouvelles_alertes(r, sains[r["jour"]], budget)[niveau]
        )
        rang = next(rangs, None)
        if rang is not None:
            delais.append(max(0, rang - e["debut_faux"]))
    n, vus = len(episodes), len(delais)
    return {
        "vus": vus,
        "part": round(vus / n, 3),
        "part_jour_meme": round(delais.count(0) / n, 3),
        "ic95": [round(x, 3) for x in wilson(vus, n)],
        "delai_median_si_vue": float(np.median(delais)) if delais else None,
    }


def resumer(sains: dict, episodes: list[dict]) -> dict:
    evalues = {j: s for j, s in sains.items() if "controles" in s}
    mois = len({(j.year, j.month) for j in evalues})
    fausses = {}
    for b in ctl.BUDGETS:
        jours = [alertes(s["controles"], b) for s in evalues.values()]
        nombres = {n: sum(j[n] for j in jours) for n in NIVEAUX}
        fausses[str(b)] = {
            n: {"nombre": k, "par_mois": round(k / mois, 2)} for n, k in nombres.items()
        }

    lignes = []
    for panne in PANNES:
        joues = [e for e in episodes if e["panne"] == panne.code]
        for e in joues:
            e["debut_faux"] = premier_jour_faux(e, sains)
        # exemple : le pays renommé n'a rien commandé de la semaine, aucun chiffre n'est faux
        miens = [e for e in joues if e["debut_faux"] is not None]
        if not miens:
            continue
        for e in miens:
            suite = [ecart(r["publie"], sains[r["jour"]]["publie"], "ca_eur") for r in e["releves"]]
            premier = e["releves"][e["debut_faux"]]
            vrai = sains[premier["jour"]]["publie"]
            e["ecart_ca"] = suite[e["debut_faux"]]
            e["ecart_export"] = ecart(premier["publie"], vrai, "part_export")
            e["pire_ecart_ca"] = max(suite, key=abs)
            autres = [
                ecart(publie, sains[j]["publie"], "ca_eur")
                for r in e["releves"]
                for j, publie in r["autres"].items()
                if j in sains
            ]
            e["ecart_ca_autre_jour"] = max(autres, key=abs) if autres else None

        def mediane(cle: str, parmi: list[dict] = miens) -> float | None:
            valeurs = [e[cle] for e in parmi if e[cle] is not None]
            return round(float(np.median(valeurs)), 4) if valeurs else None

        lignes.append(
            {
                "panne": panne.code,
                "jours_suivis": len(miens[0]["releves"]),
                "tirages": len(miens),
                "sans_effet": len(joues) - len(miens),
                "ecart_ca": mediane("ecart_ca"),
                "ecart_export": mediane("ecart_export"),
                "pire_ecart_ca": mediane("pire_ecart_ca"),
                "ecart_ca_autre_jour": mediane("ecart_ca_autre_jour"),
                "budgets": {
                    str(b): {n: mesurer(miens, evalues, n, b) for n in NIVEAUX} for b in ctl.BUDGETS
                },
            }
        )

    stats = [(s["publie"]["ca_eur"], s["controles"]["statistique"]) for s in evalues.values()]
    justes = [
        (ca / c["prevu_ca"], *(x / c["prevu_ca"] for x in c["intervalles_ca"][str(ctl.BUDGET)]))
        for ca, c in stats
        if "prevu_ca" in c
    ]
    ca, bas, haut = np.array(justes).T - 1
    return {
        "periode": [str(DEBUT), str(FIN)],
        "jours_evalues": len(evalues),
        "mois": mois,
        "budget_principal": ctl.BUDGET,
        "fausses_alertes": fausses,
        "prevision_ca": {
            "ecart_median": round(float(np.median(np.abs(ca))), 3),
            "intervalle_bas_median": round(float(np.median(bas)), 3),
            "intervalle_haut_median": round(float(np.median(haut)), 3),
        },
        "pannes": lignes,
    }


def evaluer(tirages: int = TIRAGES, processus: int = 2) -> tuple[dict, dict, list[dict]]:
    con = ouvrir()
    episodes = tirer_episodes(jours_ouverts(con), tirages)
    con.close()
    paquets = [[e for e in episodes if e["graine"] % processus == p] for p in range(processus)]
    with ProcessPoolExecutor(processus) as pool:
        retours = list(pool.map(travailler, paquets))
    sains = retours[0][0]
    joues = [e for _, paquet in retours for e in paquet]
    return resumer(sains, joues), sains, joues
