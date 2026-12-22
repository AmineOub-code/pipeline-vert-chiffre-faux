"""Le seuil statistique : budget tenu, absence signalée, cause et intervalle cohérents."""

import datetime as dt

import duckdb
import numpy as np
import pytest

from pipeline_vert import controles as ctl
from pipeline_vert.evaluation import wilson


def base_vide():
    con = duckdb.connect()
    con.execute(
        """create table indicateurs_jour (jour date, ca_eur double, ca_export_eur double,
           indice_prix double, derniere_heure double);
           create table manifeste (jour date)"""
    )
    ctl.creer_table_residus(con)
    return con


def ajouter(con, i, ligne):
    jour = dt.date(2020, 1, 1) + dt.timedelta(i)
    con.execute("insert into indicateurs_jour values (?, ?, ?, ?, ?)", [jour, *ligne])
    con.execute("insert into manifeste values (?)", [jour])
    return ctl.controle_statistique(con, jour)


def simuler(nb, part_de_pics=0.0):
    """Jours sans panne ; `part_de_pics` donne à l'indice de prix de gros écarts de temps en temps."""
    con, rng, reponses, cas = base_vide(), np.random.default_rng(0), [], []
    for i in range(nb):
        b = rng.normal(size=4)
        pic = 0.3 if rng.random() < part_de_pics else 0.0
        ligne = [
            1e4 * float(np.exp(0.2 * b[0] + 0.1 * (i % 7))),
            1e3 * float(np.exp(0.5 * b[1])),
            float(np.exp(0.02 * b[2] + pic)),
            17 + float(b[3]),
        ]
        cas.append(ligne)
        reponses.append(ajouter(con, i, ligne))
    return con, cas, reponses


def test_budget_de_fausses_alertes_tenu():
    """Sur 900 jours simulés sans panne, on attend 1 alerte pour 25 jours."""
    _, cas, reponses = simuler(1100)
    for variante in ctl.VARIANTES:
        par_mois = 25 * np.mean([1.0 in r["alertes"][variante] for r in reponses[200:]])
        assert 0.5 < par_mois < 1.6
    # la bande dessinée dans la démo dit la même chose que l'alerte, pour chaque réglage
    for ligne, r in zip(cas[200:], reponses[200:], strict=True):
        for budget in ctl.BUDGETS:
            bas, haut = r["intervalles_ca"][str(budget)]
            assert (budget in r["alertes"]["ca_seul"]) == (not bas <= ligne[0] <= haut)


def test_jour_absent_declenche():
    reponse = ctl.controle_statistique(base_vide(), dt.date(2020, 1, 1))
    assert reponse["alertes"]["ca_seul"] == ctl.BUDGETS


def test_indicateur_absent_declenche():
    """Si tous les codes produits changent, l'indice de prix n'existe plus : ce n'est pas normal."""
    con, cas, _ = simuler(200)
    ligne = [cas[-7][0], cas[-7][1], None, 17.0]
    assert ajouter(con, 200, ligne)["alertes"]["ca_et_techniques"] == ctl.BUDGETS


def test_la_cause_est_l_indicateur_qui_a_franchi_son_seuil():
    """Un indice de prix à pics a un seuil haut : son grand écart n'est pas la cause de l'alerte."""
    con, _, _ = simuler(250, part_de_pics=0.15)
    reponse = ajouter(con, 250, [1e4 * float(np.exp(1.6)), 1e3, float(np.exp(0.25)), 17.0])
    assert reponse["causes"]["1.0"] == "ca_eur"


def test_wilson():
    assert wilson(50, 100) == pytest.approx((0.404, 0.596), abs=1e-3)
