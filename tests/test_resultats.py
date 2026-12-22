"""Les taux publiés : calcul vérifié sur un mini-cas fait à la main, puis fichiers publiés cohérents."""

import datetime as dt
import json

import pytest

from pipeline_vert import controles as ctl
from pipeline_vert import demo
from pipeline_vert.evaluation import TIRAGES, resumer
from pipeline_vert.pipeline import RACINE

J1, J2, J3 = (dt.date(2011, 3, j) for j in (1, 2, 3))


def chiffres(ca, export=0.1):
    return {"ca_eur": ca, "commandes": 10, "panier_eur": ca / 10, "part_export": export}


def controles(classique=(), stat=False):
    budgets = list(ctl.BUDGETS) if stat else []
    return {
        "classique": dict.fromkeys(classique, "détail"),
        "interne": {},
        "source": {},
        "statistique": {
            "alertes": {"ca_seul": [], "ca_et_techniques": budgets},
            "causes": {},
            "intervalles_ca": {str(b): [50.0, 200.0] for b in ctl.BUDGETS},
            "prevu_ca": 80.0,
        },
    }


def mini_cas():
    """Trois jours sains à 100 €, une fausse alerte statistique le 3e. Trois épisodes d'une panne."""
    sains = {j: {"publie": chiffres(100.0), "controles": controles()} for j in (J1, J2, J3)}
    sains[J3]["controles"] = controles(stat=True)

    def jouer(graine, *jours):
        releves = [
            {"jour": j, "publie": chiffres(ca), "autres": {}, "controles": c}
            for j, (ca, c) in zip((J1, J2, J3), jours, strict=True)
        ]
        parametres = {"graine": graine}
        return dict(
            panne="prix_ttc", graine=graine, depart=0, parametres=parametres, releves=releves
        )

    ok = controles()
    return sains, [
        # faux à partir du 2e jour (+20 % puis +50 %), vu par un test classique le 3e : délai 1
        jouer(1, (100.0, ok), (120.0, ok), (150.0, controles(classique=["clé"], stat=True))),
        # faux dès le 1er jour (−10 %) ; seule alerte : celle qui aurait eu lieu sans panne
        jouer(2, (90.0, ok), (300.0, ok), (100.0, controles(stat=True))),
        # la panne ne change aucun chiffre : exclue
        jouer(3, (100.0, ok), (100.0, ok), (100.0, controles(stat=True))),
    ]


def test_resumer_sur_un_cas_calcule_a_la_main():
    resume = resumer(*mini_cas())
    (ligne,) = resume["pannes"]
    assert (ligne["tirages"], ligne["sans_effet"], ligne["jours_suivis"]) == (2, 1, 3)
    assert ligne["ecart_ca"] == pytest.approx((0.20 - 0.10) / 2)  # premier jour faux
    assert ligne["pire_ecart_ca"] == pytest.approx((0.50 + 2.00) / 2)  # pire des trois jours
    mesures = ligne["budgets"]["1.0"]
    assert (mesures["classique"]["vus"], mesures["classique"]["part"]) == (1, 0.5)
    assert mesures["classique"]["part_jour_meme"] == 0
    assert mesures["classique"]["delai_median_si_vue"] == 1
    assert mesures["statistique"]["vus"] == 0  # l'alerte du 3e jour n'est pas due à la panne
    assert mesures["statistique"]["delai_median_si_vue"] is None
    assert mesures["ensemble"]["vus"] == 1
    assert resume["fausses_alertes"]["1.0"]["statistique"] == {"nombre": 1, "par_mois": 1.0}
    assert resume["fausses_alertes"]["1.0"]["classique"]["nombre"] == 0
    assert resume["prevision_ca"]["ecart_median"] == 0.25  # 100 € pour 80 € prévus


def test_un_essai_ne_touche_pas_aux_resultats_publies(tmp_path):
    readme = "avant\n<!-- tableau -->\nancien\n<!-- /tableau -->\naprès\n"
    (tmp_path / "README.md").write_text(readme, encoding="utf-8")
    sains, episodes = mini_cas()
    resume = resumer(sains, episodes)
    assert demo.ecrire(resume, sains, episodes, 3, tmp_path).name == "resultats-essai"
    assert (tmp_path / "README.md").read_text(encoding="utf-8") == readme
    assert not (tmp_path / "resultats").exists() and not (tmp_path / "demo").exists()

    demo.ecrire(resume, sains, episodes, TIRAGES, tmp_path)
    texte = (tmp_path / "README.md").read_text(encoding="utf-8")
    assert "ancien" not in texte and texte.startswith("avant\n") and texte.endswith("après\n")
    assert (tmp_path / "demo" / "index.html").exists()


# --- fichiers publiés -------------------------------------------------------------------------


@pytest.fixture(scope="module")
def publies():
    contenu = json.loads((RACINE / "resultats" / "demo.json").read_text(encoding="utf-8"))
    return contenu["resume"], {p["code"]: p for p in contenu["pannes"]}


def test_le_tableau_du_readme_est_celui_des_resultats():
    resume = json.loads((RACINE / "resultats" / "resume.json").read_text(encoding="utf-8"))
    texte = (RACINE / "README.md").read_text(encoding="utf-8")
    assert f"<!-- tableau -->\n{demo.tableau(resume)}\n<!-- /tableau -->" in texte


def test_demo_la_veille_doublee_est_montree_fausse(publies):
    serie = publies[1]["fichier_veille"]["serie"]
    _, publie, vrai = serie[-2]
    assert publie == pytest.approx(2 * vrai, abs=1)


def test_demo_la_bande_et_l_alerte_disent_la_meme_chose(publies):
    for panne in publies[1].values():
        for s in panne["suivis"]:
            for budget, (bas, haut) in s["intervalles"].items():
                ca = s["publie"][0] if s["publie"] else 0
                assert (s["etats"][budget]["statistique_ca"] > 0) == (not bas <= ca <= haut)


def test_les_phrases_du_readme_disent_les_memes_chiffres(publies):
    resume, _ = publies
    texte = (RACINE / "README.md").read_text(encoding="utf-8")
    mesures = {p["panne"]: p["budgets"]["1.0"] for p in resume["pannes"]}

    def taux(panne, niveau):
        return round(100 * mesures[panne][niveau]["part"])

    double, double_3 = (taux("doublon_reprise", n) for n in ("statistique_ca", "statistique"))
    ttc_ca, ttc = (taux("prix_ttc", n) for n in ("statistique_ca", "statistique"))
    a_coup_sur = {n: {p for p in mesures if taux(p, n) == 100} for n in ctl.SIMPLES}
    simples = set.union(*a_coup_sur.values())
    fausses = resume["fausses_alertes"]["1.0"]
    seul, trois = fausses["statistique_ca"], fausses["statistique"]
    virgule = [f"{f['par_mois']:.2f}".replace(".", ",") for f in (seul, trois)]
    for phrase in (
        f"que **{double} fois sur 100**",
        f"{len(simples)} pannes sur 15 sont vues à chaque fois, dont {len(a_coup_sur['classique'])} par",
        f"de plus de {100 * resume['prevision_ca']['ecart_median']:.0f} % un jour sur deux",
        f"est vu {ttc_ca} fois sur 100 avec le CA seul, et {ttc} fois sur 100",
        f"{virgule[0]} et {virgule[1]} mesurées, soit {seul['nombre']} et {trois['nombre']} alertes en {resume['mois']} mois",
        f"passe de {double} à {double_3} %",
    ):
        assert phrase in texte
    # points 1 et 5 : ce que chaque niveau ajoute, et les pannes presque jamais vues
    assert a_coup_sur["interne"] - a_coup_sur["classique"] == {"fuseau_horaire"}
    ajoute_source = a_coup_sur["source"] - a_coup_sur["classique"] - a_coup_sur["interne"]
    assert ajoute_source == {"transfert_coupe"}
    assert {p for p in mesures if taux(p, "ensemble") <= 15} == {
        "commandes_rejouees",
        "devise_melangee",
        "pays_par_defaut",
        "retours_perdus",
        "reprise_purgee",
    }
