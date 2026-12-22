"""Le pipeline : dépôt des fichiers du jour, chargement, nettoyage, indicateurs."""

import datetime as dt
import shutil
from pathlib import Path

import duckdb

from pipeline_vert.pannes import Panne

RACINE = Path(__file__).resolve().parents[1]
COLONNES = "facture, ligne, produit, quantite, prix, 'GBP' as devise, horodatage, pays"
SQL = {f.stem: f.read_text(encoding="utf-8") for f in sorted((RACINE / "sql").glob("*.sql"))}


def ouvrir(chemin: str = ":memory:") -> duckdb.DuckDBPyConnection:
    """Crée un entrepôt vide, les référentiels et la table `source` (les vraies ventes)."""
    con = duckdb.connect(chemin, config={"threads": 1})
    con.execute(SQL["00_schema"])
    donnees = RACINE / "donnees"
    con.execute(f"insert into ref_pays from read_csv('{donnees}/pays.csv', header = true)")
    con.execute(f"insert into ref_taux from read_csv('{donnees}/taux_gbp_eur.csv', header = true)")
    con.execute(f"create table source as from '{donnees}/ventes.parquet'")
    return con


def jours_ouverts(con: duckdb.DuckDBPyConnection) -> list[dt.date]:
    return [j for (j,) in con.execute("select distinct jour from source order by jour").fetchall()]


def deposer(
    con: duckdb.DuckDBPyConnection,
    jour: dt.date,
    depot: Path,
    panne: Panne | None = None,
    parametres: dict | None = None,
) -> None:
    """Joue le rôle de la source : écrit le fichier du jour et son total de contrôle."""
    for ancien in depot.glob(f"*_{jour}*.csv"):
        ancien.unlink()
    valeurs = {"jour": jour, "colonnes": COLONNES} | (parametres or {})

    def appliquer(etage: str) -> None:
        if panne and panne.etage == etage and panne.sql != "copie":
            requete = panne.sql.format(**valeurs)
            con.execute(f"create or replace temp table extrait as {requete}")

    con.execute(
        f"create or replace temp table extrait as select {COLONNES} from source where jour = ?",
        [jour],
    )
    appliquer("source")
    con.execute(
        f"""copy (select '{jour}' as jour, count(*) as nb_lignes, sum(quantite * prix) as montant_gbp
                  from extrait) to '{depot}/manifeste_{jour}.csv' (header)"""
    )
    appliquer("transport")
    fichier = depot / f"ventes_{jour}.csv"
    con.execute(f"copy (from extrait order by horodatage, facture, ligne) to '{fichier}' (header)")
    if panne and panne.sql == "copie":
        shutil.copy(fichier, depot / f"ventes_{jour}_reprise.csv")


def executer(con: duckdb.DuckDBPyConnection, jour: dt.date, depot: Path) -> None:
    """Traite un jour. Se rejoue autant de fois que l'on veut sans créer de doublon.

    « Vert » veut dire : aucune exception. Un fichier illisible arrête le traitement.
    """
    con.execute("set variable jour = ?::date", [jour])
    con.execute("set variable motif_ventes = ?", [f"{depot}/ventes_{jour}*.csv"])
    con.execute("set variable motif_manifeste = ?", [f"{depot}/manifeste_{jour}.csv"])
    for etape in ("01_charger", "02_ventes", "03_indicateurs"):
        con.execute(SQL[etape])
