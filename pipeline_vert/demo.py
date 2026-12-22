"""Écrit les résultats : resume.json, detection.csv, tableau du README et page de démonstration."""

import csv
import json
from pathlib import Path

from pipeline_vert import controles as ctl
from pipeline_vert.evaluation import NIVEAUX, TIRAGES, alertes, nouvelles_alertes
from pipeline_vert.pannes import PANNES
from pipeline_vert.pipeline import RACINE

CONTEXTE = 28  # jours affichés avant la panne
TITRES = {p.code: p.titre for p in PANNES}


def indicateur_cle(code: str) -> str:
    """Le chiffre que la panne fausse : le CA, sauf quand il reste juste."""
    return "part_export" if code == "pays_par_defaut" else "ca_eur"


def choisir(episodes: list[dict], code: str) -> dict:
    """L'épisode du milieu quand on les range par taille de l'erreur : ni le pire, ni le plus discret."""
    cle = "ecart_export" if indicateur_cle(code) == "part_export" else "ecart_ca"
    miens = [e for e in episodes if e["panne"] == code and e["debut_faux"] is not None]
    miens.sort(key=lambda e: (abs(e[cle]), e["graine"]))
    return miens[len(miens) // 2]


def arrondir(publie: dict | None) -> list | None:
    return publie and [round(publie[n], 4 if n == "part_export" else 2) for n in ctl.PUBLIES]


def fiche(panne, episode: dict, sains: dict) -> dict:
    """Tout ce que la page affiche pour une panne."""
    jours = sorted(sains)
    releves = {r["jour"]: r for r in episode["releves"]}
    # CA publié : celui des jours suivis, et celui des jours déjà publiés que la panne a changés
    publies = {j: p for r in episode["releves"] for j, p in r["autres"].items() if j in sains}
    publies |= {j: r["publie"] for j, r in releves.items()}
    premier = jours.index(min(releves))
    # pour une reprise, on montre aussi les jours écoulés depuis le jour rejoué
    dernier = episode["depart"] if panne.code == "reprise_purgee" else premier + len(releves)

    def etats(jour, r: dict, budget: float) -> dict[str, int]:
        """1 : alerte due à la panne ; 2 : alerte qui aurait eu lieu sans elle ; 0 : silence."""
        dues = nouvelles_alertes(r, sains[jour], budget)
        toutes = alertes(r["controles"], budget)
        return {n: 1 if dues[n] else 2 if toutes[n] else 0 for n in NIVEAUX if n != "ensemble"}

    return {
        "code": panne.code,
        "titre": panne.titre,
        "explication": panne.explication,
        "durable": panne.durable,
        "reglage": panne.decrire(episode["parametres"]),
        "cle": indicateur_cle(panne.code),
        "premier_faux": episode["debut_faux"],
        "serie": [
            [
                str(j),
                round((publies[j] or {"ca_eur": 0})["ca_eur"] if j in publies else vrai),
                round(vrai),
            ]
            for j in jours[max(0, premier - CONTEXTE) : dernier]
            for vrai in [sains[j]["publie"]["ca_eur"]]
        ],
        "suivis": [
            {
                "jour": str(jour),
                "publie": arrondir(r["publie"]),
                "vrai": arrondir(sains[jour]["publie"]),
                "autres": [
                    [str(j), arrondir(p), arrondir(sains[j]["publie"])]
                    for j, p in r["autres"].items()
                    if j in sains
                ],
                "etats": {str(b): etats(jour, r, b) for b in ctl.BUDGETS},
                "details": {n: r["controles"][n] for n in ctl.SIMPLES},
                "causes": r["controles"]["statistique"]["causes"],
                "intervalles": {
                    b: [round(x, 2) for x in bornes]
                    for b, bornes in r["controles"]["statistique"]["intervalles_ca"].items()
                },
            }
            for jour, r in releves.items()
        ],
    }


def pourcent(x: float) -> str:
    return f"{100 * x:+.{1 if abs(x) < 0.01 else 0}f} %".replace("-", "−").replace(".", ",")


def tableau(resume: dict) -> str:
    """Le tableau du README. Aucun chiffre n'est recopié à la main."""
    b = str(ctl.BUDGET)
    colonnes = [n for n in NIVEAUX if n != "ensemble"]
    lignes = [
        "| Panne | Jours suivis | Écart sur le CA, premier jour faux | Classiques | Internes | Source | Stat. CA | Stat. CA + 3 | Délai quand elle est vue |",
        "|---|--:|--:|--:|--:|--:|--:|--:|--:|",
    ]
    for p in resume["pannes"]:
        m = p["budgets"][b]
        delai, vus = m["ensemble"]["delai_median_si_vue"], m["ensemble"]["vus"]
        quand = "—" if not vus else f"{delai:g} j".replace(".", ",") if delai else "jour même"
        ca = "0 % (export faux)" if p["panne"] == "pays_par_defaut" else pourcent(p["ecart_ca"])
        parts = " | ".join(f"{100 * m[n]['part']:.0f} %" for n in colonnes)
        lignes.append(
            f"| {TITRES[p['panne']]} | {p['jours_suivis']} | {ca} | {parts} | {quand} ({vus} cas sur {p['tirages']}) |"
        )
    fausses = resume["fausses_alertes"][b]
    parts = " | ".join(f"{fausses[n]['par_mois']:.2f}".replace(".", ",") for n in colonnes)
    nombres = " | ".join(str(fausses[n]["nombre"]) for n in colonnes)
    lignes.append(f"| **Fausses alertes par mois** | | | {parts} | |")
    lignes.append(f"| **Nombre en {resume['mois']} mois** | | | {nombres} | |")
    return "\n".join(lignes)


def ecrire_csv(resume: dict, chemin: Path) -> None:
    mesures = ("part", "part_jour_meme", "vus", "delai_median_si_vue")
    cles = [k for k in resume["pannes"][0] if k != "budgets"]
    with open(chemin, "w", newline="", encoding="utf-8") as f:
        sortie = csv.writer(f, lineterminator="\n")
        sortie.writerow(cles + [f"{n}_{m}" for n in NIVEAUX for m in mesures])
        for p in resume["pannes"]:
            principal = p["budgets"][str(ctl.BUDGET)]
            sortie.writerow(
                [p[k] for k in cles] + [principal[n][m] for n in NIVEAUX for m in mesures]
            )


def ecrire(
    resume: dict, sains: dict, episodes: list[dict], tirages: int, racine: Path = RACINE
) -> Path:
    """Un essai (autre nombre de tirages) va dans resultats-essai/ et ne touche à rien de publié."""
    publie = tirages == TIRAGES
    dossier = racine / ("resultats" if publie else "resultats-essai")
    dossier.mkdir(exist_ok=True)
    texte = json.dumps(resume, ensure_ascii=False, indent=1)
    (dossier / "resume.json").write_text(texte + "\n", encoding="utf-8")
    ecrire_csv(resume, dossier / "detection.csv")
    presentes = {p["panne"] for p in resume["pannes"]}
    fiches = [fiche(p, choisir(episodes, p.code), sains) for p in PANNES if p.code in presentes]
    contenu = {"resume": resume, "pannes": fiches}
    texte = json.dumps(contenu, ensure_ascii=False, separators=(",", ":"))
    (dossier / "demo.json").write_text(texte + "\n", encoding="utf-8")
    if publie:
        chemin = racine / "README.md"
        avant, reste = chemin.read_text(encoding="utf-8").split("<!-- tableau -->\n")
        apres = reste.split("<!-- /tableau -->")[1]
        bloc = f"<!-- tableau -->\n{tableau(resume)}\n<!-- /tableau -->"
        chemin.write_text(avant + bloc + apres, encoding="utf-8")
        fabriquer(racine)
    return dossier


def fabriquer(racine: Path = RACINE) -> None:
    """Colle les résultats dans le modèle : la page finale tient en un seul fichier."""
    modele = (RACINE / "demo" / "modele.html").read_text(encoding="utf-8")
    donnees = (racine / "resultats" / "demo.json").read_text(encoding="utf-8").strip()
    page = modele.replace("/*DONNEES*/null", donnees.replace("</", "<\\/"))
    (racine / "demo").mkdir(exist_ok=True)
    (racine / "demo" / "index.html").write_text(page, encoding="utf-8")
