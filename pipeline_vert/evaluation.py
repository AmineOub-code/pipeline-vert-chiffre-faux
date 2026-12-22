"""Mesure : 15 pannes x N tirages (jour de départ et gravité au hasard), 7 jours ouverts suivis.

Le contrefactuel est exact : chaque épisode part de l'entrepôt sain de la veille, tourne dans une
transaction, puis est annulé. Une alerte ne compte que si le même jour sain n'alertait pas.
"""

import csv
import datetime as dt
import json
import math
import tempfile
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

from pipeline_vert import controles as ctl
from pipeline_vert.pannes import PANNES, PAR_CODE, RECUL_REPRISE
from pipeline_vert.pipeline import RACINE, deposer, executer, jours_ouverts, ouvrir

DEBUT = dt.date(2010, 7, 1)  # avant : réglage des bornes et des seuils
FIN = dt.date(2011, 11, 30)
HORIZON = 7
RESULTATS = RACINE / "resultats"
NIVEAUX = ["classique", "reconciliation", "statistique_ca", "statistique", "ensemble"]
PREMIERE_GRAINE = 1000  # les graines 0 à 99 ont servi à la mise au point


def tirer_episodes(jours: list[dt.date], tirages: int) -> list[dict]:
    """Même jour de départ pour toutes les pannes d'une graine ; gravité propre à chaque panne."""
    jours = [j for j in jours if j <= FIN]
    possibles = [i for i, j in enumerate(jours[: 1 - HORIZON]) if j >= DEBUT]
    episodes = []
    for graine in range(PREMIERE_GRAINE, PREMIERE_GRAINE + tirages):
        depart = int(np.random.default_rng(graine).choice(possibles))
        for rang, panne in enumerate(PANNES):
            parametres = panne.tirer(np.random.default_rng([graine, rang]))
            episodes.append(
                {
                    "panne": panne.code,
                    "graine": graine,
                    "depart": depart,
                    "parametres": parametres | {"graine": graine},
                }
            )
    return episodes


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
            statut = executer(con, jours[i], depot)
            releves.append(
                {
                    "jour": jours[i],
                    "statut": statut,
                    "publie": lire_indicateurs(con, jours[i]),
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
    reponse = {
        "classique": bool(controles["classique"]),
        "reconciliation": bool(controles["reconciliation"]),
        "statistique_ca": budget in stat["ca_seul"],
        "statistique": budget in stat["ca_et_techniques"],
    }
    reponse["ensemble"] = (
        reponse["classique"] or reponse["reconciliation"] or reponse["statistique"]
    )
    return reponse


def nouvelles_alertes(releve: dict, sain: dict, budget: float = ctl.BUDGET) -> dict[str, bool]:
    """Alertes dues à la panne : le même jour, sans panne, le niveau ne disait rien.

    Pour les niveaux 1 et 2, on compare contrôle par contrôle.
    """
    avec, sans = alertes(releve["controles"], budget), alertes(sain["controles"], budget)
    reponse = {
        n: bool(set(releve["controles"][n]) - set(sain["controles"][n]))
        for n in ("classique", "reconciliation")
    }
    for n in ("statistique_ca", "statistique"):
        reponse[n] = avec[n] and not sans[n]
    reponse["ensemble"] = (
        reponse["classique"] or reponse["reconciliation"] or reponse["statistique"]
    )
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


def resumer(sains: dict, episodes: list[dict]) -> dict:
    evalues = {j: s for j, s in sains.items() if "controles" in s}
    mois = len({(j.year, j.month) for j in evalues})
    fausses = {
        str(b): {
            n: round(sum(alertes(s["controles"], b)[n] for s in evalues.values()) / mois, 2)
            for n in NIVEAUX
        }
        for b in ctl.BUDGETS
    }
    justes = [
        (s["publie"]["ca_eur"], c["prevu_ca"], *c["intervalle_ca"])
        for s in evalues.values()
        if "prevu_ca" in (c := s["controles"]["statistique"])
    ]
    ca, prevu, plancher, plafond = np.array(justes).T
    causes = defaultdict(int)
    for s in evalues.values():
        for nom in s["controles"]["classique"]:
            causes[nom] += 1

    lignes = []
    for panne in PANNES:
        miens = [e for e in episodes if e["panne"] == panne.code]
        # un jour déjà évalué sain sert de référence ; les reprises d'avant DEBUT sont écartées
        miens = [e for e in miens if all(r["jour"] in evalues for r in e["releves"])]
        joues = len(miens)
        for e in miens:
            e["debut_faux"] = premier_jour_faux(e, sains)
        # exemple : le pays renommé n'a rien commandé de la semaine, aucun chiffre n'est faux
        miens = [e for e in miens if e["debut_faux"] is not None]
        ligne = {"panne": panne.code, "tirages": len(miens), "sans_effet": joues - len(miens)}
        for nom, cle in (("ca_eur", "ecart_ca"), ("part_export", "ecart_export")):
            pires = [
                max(
                    (ecart(r["publie"], sains[r["jour"]]["publie"], nom) for r in e["releves"]),
                    key=abs,
                )
                for e in miens
            ]
            ligne[cle] = round(float(np.median(pires)), 4)
            for e, pire in zip(miens, pires, strict=True):
                e[cle] = pire
        ligne["budgets"] = {}
        for b in ctl.BUDGETS:
            mesures = {}
            for n in NIVEAUX:
                delais = []
                for e in miens:
                    oui = [
                        k
                        for k, r in enumerate(e["releves"])
                        if nouvelles_alertes(r, evalues[r["jour"]], b)[n]
                    ]
                    delais.append(max(0, oui[0] - e["debut_faux"]) if oui else None)
                vus = [d for d in delais if d is not None]
                bas, haut = wilson(len(vus), len(miens))
                mesures[n] = {
                    "jour_meme": round(sum(d == 0 for d in vus) / len(miens), 3),
                    "en_7_jours": round(len(vus) / len(miens), 3),
                    "ic95": [round(bas, 3), round(haut, 3)],
                    "delai_median": float(np.median(vus)) if vus else None,
                }
            ligne["budgets"][str(b)] = mesures
        lignes.append(ligne)
    return {
        "periode": [str(DEBUT), str(FIN)],
        "jours_evalues": len(evalues),
        "mois": mois,
        "horizon": HORIZON,
        "budget_principal": ctl.BUDGET,
        "fausses_alertes_par_mois": fausses,
        "causes_fausses_alertes_classiques": dict(causes),
        "prevision_ca": {
            "ecart_median": round(float(np.median(np.abs(ca / prevu - 1))), 3),
            "intervalle_bas_median": round(float(np.median(plancher / prevu - 1)), 3),
            "intervalle_haut_median": round(float(np.median(plafond / prevu - 1)), 3),
        },
        "pannes": lignes,
    }


def ecrire_tableau(resume: dict) -> None:
    b = str(ctl.BUDGET)
    with open(RESULTATS / "detection.csv", "w", newline="", encoding="utf-8") as f:
        sortie = csv.writer(f, lineterminator="\n")
        sortie.writerow(
            ["panne", "tirages", "sans_effet", "ecart_ca", "ecart_export"]
            + [f"{n}_{m}" for n in NIVEAUX for m in ("jour_meme", "en_7_jours", "delai_median")]
        )
        for p in resume["pannes"]:
            mesures = p["budgets"][b]
            sortie.writerow(
                [p["panne"], p["tirages"], p["sans_effet"], p["ecart_ca"], p["ecart_export"]]
                + [
                    mesures[n][m]
                    for n in NIVEAUX
                    for m in ("jour_meme", "en_7_jours", "delai_median")
                ]
            )


def evaluer(tirages: int = 100, processus: int = 2) -> tuple[dict, dict, list[dict]]:
    con = ouvrir()
    episodes = tirer_episodes(jours_ouverts(con), tirages)
    con.close()
    paquets = [[e for e in episodes if e["graine"] % processus == p] for p in range(processus)]
    with ProcessPoolExecutor(processus) as pool:
        retours = list(pool.map(travailler, paquets))
    sains = retours[0][0]
    joues = [e for _, paquet in retours for e in paquet]
    assert all(r["statut"] == "vert" for e in joues for r in e["releves"])
    resume = resumer(sains, joues)
    RESULTATS.mkdir(exist_ok=True)
    (RESULTATS / "resume.json").write_text(
        json.dumps(resume, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    ecrire_tableau(resume)
    return resume, sains, joues
