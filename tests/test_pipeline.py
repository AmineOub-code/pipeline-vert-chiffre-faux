"""Le pipeline est rejouable, et chaque panne le laisse vert en faussant un chiffre."""

import datetime as dt
import re

import duckdb
import numpy as np
import pytest

from pipeline_vert import controles as ctl
from pipeline_vert.evaluation import jouer_episode, tirer_episodes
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


def simples(controles):
    """Tous les contrôles en échec, sans la statistique."""
    return {nom for niveau, c in controles.items() if niveau != "statistique" for nom in c}


def test_jour_sain_sans_alerte(monde):
    _, controles = verite(monde)
    assert simples(controles) == set()


def test_un_fichier_illisible_arrete_le_pipeline(monde):
    """« Vert » n'a de sens que si le pipeline peut être rouge."""
    con, _, depot = monde
    deposer(con, DEPART, depot)
    (depot / f"ventes_{DEPART}.csv").write_text("facture,ligne\nabc,pas un nombre\n")
    with pytest.raises(duckdb.Error):
        executer(con, DEPART, depot)


def traiter_fichier_modifie(monde, modifier):
    """Dépose le jour DEPART, modifie les fichiers à la main, exécute, contrôle, annule."""
    con, _, depot = monde
    con.execute("begin")
    try:
        deposer(con, DEPART, depot)
        modifier(depot / f"ventes_{DEPART}.csv", depot / f"manifeste_{DEPART}.csv")
        executer(con, DEPART, depot)
        return ctl.controler(con, DEPART)
    finally:
        con.execute("rollback")


@pytest.mark.parametrize("contenu", ["", "2010-03-09,1500,20000\n"], ids=["vide", "de la veille"])
def test_total_de_controle_absent(monde, contenu):
    """Fichier coupé de moitié et total de contrôle absent : le silence serait une panne de plus."""

    def couper(ventes, manifeste):
        lignes = ventes.read_text().splitlines(keepends=True)
        ventes.write_text("".join(lignes[: len(lignes) // 2]))
        manifeste.write_text("jour,nb_lignes,montant_gbp\n" + contenu)

    assert "lignes reçues = lignes annoncées" in simples(traiter_fichier_modifie(monde, couper))


def test_devise_vide(monde):
    def vider(ventes, _):
        ventes.write_text(ventes.read_text().replace(",GBP,", ",,"))

    assert "devise attendue" in simples(traiter_fichier_modifie(monde, vider))


def test_fichier_vide_compte_zero_ligne(monde):
    def vider(ventes, _):
        ventes.write_text(ventes.read_text().splitlines(keepends=True)[0])

    detail = traiter_fichier_modifie(monde, vider)["classique"]["nombre de lignes dans les bornes"]
    assert re.findall(r"\d+", detail) == ["0"]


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
        ("doublon_reprise", "source", "lignes reçues = lignes annoncées"),
        ("transfert_coupe", "source", "lignes reçues = lignes annoncées"),
        ("fichier_veille", "source", "montant reçu = montant annoncé"),
        ("fuseau_horaire", "interne", "montant publié = montant du fichier"),
    ],
)
def test_le_bon_controle_echoue(monde, code, niveau, controle):
    parametres = PAR_CODE[code].tirer(np.random.default_rng(3))
    assert controle in episode(monde, code, **parametres)[0]["controles"][niveau]


def test_pays_inconnu_vu_des_le_niveau_classique(monde):
    """C'est le test « relationships » de dbt : il n'appartient pas à la réconciliation."""
    releves = episode(monde, "jointure_perte", pays="EIRE", nouveau="Ireland")
    assert any(r["controles"]["classique"] for r in releves)


def test_les_controles_simples_sont_aveugles_si_la_source_se_trompe(monde):
    for code in ("prix_ttc", "retours_perdus", "devise_melangee"):
        assert all(simples(r["controles"]) == set() for r in episode(monde, code))


def test_jointure_multiplie_vue_par_les_comptages(monde):
    releves = episode(monde, "jointure_multiplie", pays="EIRE")
    assert any("aucune ligne perdue ou multipliée" in r["controles"]["interne"] for r in releves)


def test_fichier_veille_double_aussi_la_veille(monde):
    con, jours, _ = monde
    veille = jours[jours.index(DEPART) - 1]
    vrai = photo(con)[-1]
    (releve,) = episode(monde, "fichier_veille")
    assert releve["publie"] is None
    assert vrai[0] == veille
    assert releve["autres"][veille]["ca_eur"] == pytest.approx(2 * vrai[1])


def test_jours_de_depart_tous_differents(monde):
    episodes = tirer_episodes(monde[1], 100)
    assert len({e["depart"] for e in episodes}) == 100


def test_reglages_decrits_en_francais():
    assert PAR_CODE["transfert_coupe"].decrire({"part": 0.59}) == "41 % des lignes perdues"
    rng = np.random.default_rng(0)
    parametres = PAR_CODE["jointure_multiplie"].tirer(rng)
    assert set(parametres) == {"pays"}, "le pays est en double, il n'est pas renommé"
    for panne in PANNES:
        assert "{" not in panne.decrire(panne.tirer(rng))
