"""Exporte un épisode par panne et fabrique la page de démonstration."""

import json

from pipeline_vert import controles as ctl
from pipeline_vert.evaluation import RESULTATS, alertes, nouvelles_alertes
from pipeline_vert.pannes import PANNES
from pipeline_vert.pipeline import RACINE

CONTEXTE = 28  # jours affichés avant la panne


def choisir(episodes: list[dict], code: str) -> dict:
    """L'épisode médian par la taille de l'erreur : ni le plus voyant, ni le plus discret."""
    cle = "ecart_export" if code == "pays_par_defaut" else "ecart_ca"
    miens = sorted(
        (e for e in episodes if e["panne"] == code and cle in e), key=lambda e: abs(e[cle])
    )
    return miens[len(miens) // 2]


def arrondir(publie: dict | None) -> list | None:
    return publie and [round(publie[n], 4 if n == "part_export" else 2) for n in ctl.PUBLIES]


def exporter(resume: dict, sains: dict, episodes: list[dict]) -> None:
    jours = sorted(sains)
    fiches = []
    for panne in PANNES:
        episode = choisir(episodes, panne.code)
        releves = {r["jour"]: r for r in episode["releves"]}
        premier = jours.index(min(releves))
        # pour une reprise, on montre aussi les jours écoulés depuis le jour rejoué
        dernier = episode["depart"] if panne.code == "reprise_purgee" else premier + len(releves)
        suivis = []
        for jour, r in releves.items():
            stat = r["controles"]["statistique"]
            etats = {}
            for b in ctl.BUDGETS:
                dues = nouvelles_alertes(r, sains[jour], b)
                toutes = alertes(r["controles"], b)
                etats[str(b)] = {
                    n: 1 if dues[n] else 2 if toutes[n] else 0
                    for n in ("classique", "reconciliation", "statistique_ca", "statistique")
                }
            suivis.append(
                {
                    "jour": str(jour),
                    "publie": arrondir(r["publie"]),
                    "vrai": arrondir(sains[jour]["publie"]),
                    "etats": etats,
                    "classique": r["controles"]["classique"],
                    "reconciliation": r["controles"]["reconciliation"],
                    "pire": stat["pire"],
                    "intervalle": [round(x) for x in stat.get("intervalle_ca", [])],
                }
            )
        serie = [
            [
                str(j),
                round((releves[j]["publie"] or {"ca_eur": 0})["ca_eur"] if j in releves else s),
                round(s),
            ]
            for j in jours[max(0, premier - CONTEXTE) : dernier]
            for s in [sains[j]["publie"]["ca_eur"]]
        ]
        fiches.append(
            {
                "code": panne.code,
                "titre": panne.titre,
                "explication": panne.explication,
                "etage": panne.etage,
                "durable": panne.durable,
                "parametres": {k: v for k, v in episode["parametres"].items() if k != "graine"},
                "graine": episode["graine"],
                "serie": serie,
                "suivis": suivis,
            }
        )
    contenu = {"resume": resume, "pannes": fiches}
    (RESULTATS / "demo.json").write_text(
        json.dumps(contenu, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8"
    )


def tableau_readme(resume: dict) -> None:
    """Réécrit le tableau du README à partir des résultats : aucun chiffre recopié à la main."""
    b, titres = str(ctl.BUDGET), {p.code: p.titre for p in PANNES}
    lignes = [
        "| Panne | Erreur médiane sur le CA | Classiques | Réconciliation | Statistique, CA seul | Statistique, CA + 3 | Délai médian, ensemble |",
        "|---|--:|--:|--:|--:|--:|--:|",
    ]
    for p in resume["pannes"]:
        m = p["budgets"][b]
        parts = [
            f"{100 * m[n]['en_7_jours']:.0f} %"
            for n in ("classique", "reconciliation", "statistique_ca", "statistique")
        ]
        delai = m["ensemble"]["delai_median"]
        if m["ensemble"]["en_7_jours"] < 0.05:
            texte = "non détectée"
        else:
            texte = f"{delai:.0f} j" if delai else "jour même"
        ca = f"{100 * p['ecart_ca']:+.{1 if abs(p['ecart_ca']) < 0.01 else 0}f} %".replace("-", "−")
        ca = "0 % (export faux)" if p["panne"] == "pays_par_defaut" else ca.replace(".", ",")
        lignes.append(f"| {titres[p['panne']]} | {ca} | {' | '.join(parts)} | {texte} |")
    fausses = resume["fausses_alertes_par_mois"][b]
    parts = [
        f"{fausses[n]:.2f}".replace(".", ",")
        for n in ("classique", "reconciliation", "statistique_ca", "statistique")
    ]
    lignes.append(f"| **Fausses alertes par mois** | | {' | '.join(parts)} | |")
    chemin = RACINE / "README.md"
    texte = chemin.read_text(encoding="utf-8")
    avant, reste = texte.split("<!-- tableau -->\n")[0], texte.split("<!-- /tableau -->")[1]
    bloc = "<!-- tableau -->\n" + "\n".join(lignes) + "\n<!-- /tableau -->"
    chemin.write_text(avant + bloc + reste, encoding="utf-8")


def fabriquer() -> None:
    """Colle les résultats dans le modèle : la page finale tient en un seul fichier."""
    modele = (RACINE / "demo" / "modele.html").read_text(encoding="utf-8")
    donnees = (RESULTATS / "demo.json").read_text(encoding="utf-8").strip()
    page = modele.replace("/*DONNEES*/null", donnees.replace("</", "<\\/"))
    (RACINE / "demo" / "index.html").write_text(page, encoding="utf-8")
