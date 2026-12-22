"""Le seuil statistique tient le budget de fausses alertes annoncé."""

import datetime as dt

import duckdb
import numpy as np

from pipeline_vert import controles as ctl
from pipeline_vert.evaluation import wilson


def test_budget_de_fausses_alertes_tenu():
    """Sur 900 jours simulés sans panne, on attend 1 alerte pour 25 jours."""
    con = duckdb.connect()
    con.execute(
        """create table indicateurs_jour (jour date, ca_eur double, ca_export_eur double,
           indice_prix double, derniere_heure double);
           create table manifeste (jour date)"""
    )
    ctl.creer_table_residus(con)
    rng, alertes = np.random.default_rng(0), []
    for i in range(1100):
        jour = dt.date(2020, 1, 1) + dt.timedelta(i)
        bruit = rng.normal(size=4)
        ligne = [
            jour,
            1e4 * float(np.exp(0.2 * bruit[0] + 0.1 * jour.weekday())),
            1e3 * float(np.exp(0.5 * bruit[1])),
            float(np.exp(0.02 * bruit[2])),
            17 + float(bruit[3]),
        ]
        con.execute("insert into indicateurs_jour values (?, ?, ?, ?, ?)", ligne)
        con.execute("insert into manifeste values (?)", [jour])
        alertes.append(ctl.controle_statistique(con, jour)["alertes"])
    for variante in ctl.VARIANTES:
        par_mois = 25 * np.mean([1.0 in a[variante] for a in alertes[200:]])
        assert 0.5 < par_mois < 1.6


def test_jour_absent_declenche():
    con = duckdb.connect()
    con.execute(
        """create table indicateurs_jour (jour date, ca_eur double, ca_export_eur double,
           indice_prix double, derniere_heure double);
           create table manifeste (jour date)"""
    )
    ctl.creer_table_residus(con)
    assert ctl.controle_statistique(con, dt.date(2020, 1, 1))["alertes"]["ca_seul"] == ctl.BUDGETS


def test_wilson():
    bas, haut = wilson(50, 100)
    assert round(bas, 3) == 0.404 and round(haut, 3) == 0.596
