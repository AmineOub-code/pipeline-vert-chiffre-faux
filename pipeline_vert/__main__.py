"""python -m pipeline_vert {construire, evaluer, demo}"""

import argparse
import time

from pipeline_vert import demo
from pipeline_vert.evaluation import evaluer
from pipeline_vert.pipeline import RACINE, deposer, executer, jours_ouverts, ouvrir


def construire() -> None:
    """Rejoue tout l'historique sain dans entrepot.duckdb, pour l'explorer en SQL."""
    depot, base = RACINE / "depot", RACINE / "entrepot.duckdb"
    depot.mkdir(exist_ok=True)
    base.unlink(missing_ok=True)
    con = ouvrir(str(base))
    for jour in jours_ouverts(con):
        deposer(con, jour, depot)
        executer(con, jour, depot)
    nb = con.execute("select count(*) from indicateurs_jour").fetchone()[0]
    print(f"{nb} jours chargés dans {base.name}")


def main() -> None:
    analyse = argparse.ArgumentParser(prog="python -m pipeline_vert")
    analyse.add_argument("action", choices=["construire", "evaluer", "demo"])
    analyse.add_argument("--tirages", type=int, default=100, help="tirages par panne")
    options = analyse.parse_args()
    if options.action == "construire":
        construire()
    if options.action == "evaluer":
        debut = time.time()
        resume, sains, episodes = evaluer(options.tirages)
        demo.exporter(resume, sains, episodes)
        demo.tableau_readme(resume)
        print(f"{len(episodes)} épisodes en {time.time() - debut:.0f} s, voir resultats/")
    if options.action in ("evaluer", "demo"):
        demo.fabriquer()


if __name__ == "__main__":
    main()
