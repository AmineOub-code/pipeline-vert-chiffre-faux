"""Le pipeline est rejouable, et chaque panne le laisse vert en faussant un chiffre."""

import datetime as dt

import numpy as np
import pytest

from pipeline_vert import controles as ctl
from pipeline_vert.evaluation import jouer_episode
from pipeline_vert.pannes import PANNES, PAR_CODE
from pipeline_vert.pipeline import deposer, executer, jours_ouverts, ouvrir

DEPART = dt.date(2010, 3, 10)


@pytest.fixture(scope="module")
def monde(tmp_path_factory):
    """Entrepôt sain arrêté la veille de DEPART (environ 80 jours ouverts)."""
    con, depot = ouvrir(), tmp_path_factory.mktemp("depot")
    ctl.creer_table_residus(con)
    jours = jours_ouverts(con)
    for jour in jours[: jours.index(DEPART)]:
        deposer(con, jour, depot)
        executer(con, jour, depot)
    ctl.calibrer_bornes(con)
    return con, jours, depot


def photo(con):
    lignes = con.execute("select * from indicateurs_jour order by jour").fetchall()
    return [[-1 if v is None else v for v in ligne] for ligne in lignes]


def episode(monde, code, **parametres):
    con, jours, depot = monde
    e = {"panne": code, "depart": jours.index(DEPART), "parametres": {"graine": 1} | parametres}
    return jouer_episode(con, jours, e, depot)


def verite(monde):
    """Chiffres et contrôles du jour DEPART sans panne."""
    con, _, depot = monde
    con.execute("begin")
    deposer(con, DEPART, depot)
    executer(con, DEPART, depot)
    reponse = photo(con)[-1], ctl.controler(con, DEPART)
    con.execute("rollback")
    return reponse


def test_rejouer_ne_change_rien(monde):
    con, jours, depot = monde
    avant, nb = photo(con), con.execute("select count(*) from ventes").fetchone()
    for jour in jours[10:13]:
        deposer(con, jour, depot)
        executer(con, jour, depot)
        executer(con, jour, depot)
    # la somme de flottants peut changer au dernier chiffre : on compare à 1e-9 près
    for a, b in zip(avant, photo(con), strict=True):
        assert a[0] == b[0] and a[1:] == pytest.approx(b[1:], rel=1e-9)
    assert con.execute("select count(*) from ventes").fetchone() == nb


def test_jour_sain_sans_alerte(monde):
    _, controles = verite(monde)
    assert controles["classique"] == {} and controles["reconciliation"] == {}


@pytest.mark.parametrize("panne", PANNES, ids=lambda p: p.code)
def test_panne_verte_mais_chiffre_faux(monde, panne):
    con = monde[0]
    (_, *vrai), _ = verite(monde)
    avant = photo(con)
    if panne.code == "reprise_purgee":
        vrai = list(avant[-20][1:])
    parametres = panne.tirer(np.random.default_rng(3))
    if "heure" in parametres:
        parametres["heure"] = 14  # ce jour-là, la dernière commande arrive avant 17 h
    releves = episode(monde, panne.code, **parametres)
    assert all(r["statut"] == "vert" for r in releves)
    if panne.code not in ("jointure_perte", "jointure_multiplie", "taux_fige"):
        # ces trois-là peuvent ne rien fausser le premier jour (pays absent, taux du jour identique)
        publie = releves[0]["publie"]
        faux = [publie[n] for n in ctl.PUBLIES] if publie else [None] * 4
        assert faux != pytest.approx([vrai[0], vrai[1], vrai[2], vrai[4]], rel=1e-9)
    assert photo(con) == avant, "l'épisode doit être annulé"


@pytest.mark.parametrize(
    ("code", "niveau", "controle"),
    [
        ("doublon_reprise", "classique", "clé (facture, ligne) unique"),
        ("prix_centimes", "classique", "prix dans les bornes"),
        ("doublon_reprise", "reconciliation", "lignes reçues = lignes annoncées"),
        ("fichier_veille", "reconciliation", "montant reçu = montant annoncé"),
        ("fuseau_horaire", "reconciliation", "montant du jour publié = montant du fichier"),
    ],
)
def test_le_bon_controle_echoue(monde, code, niveau, controle):
    parametres = PAR_CODE[code].tirer(np.random.default_rng(3))
    assert controle in episode(monde, code, **parametres)[0]["controles"][niveau]


def test_la_reconciliation_est_aveugle_si_la_source_se_trompe(monde):
    for code in ("prix_ttc", "retours_perdus", "devise_melangee"):
        assert all(r["controles"]["reconciliation"] == {} for r in episode(monde, code))


def test_jointure_multiplie_vue_par_les_comptages(monde):
    releves = episode(monde, "jointure_multiplie", pays="EIRE")
    assert any(
        "aucune ligne perdue ou multipliée" in r["controles"]["reconciliation"] for r in releves
    )
