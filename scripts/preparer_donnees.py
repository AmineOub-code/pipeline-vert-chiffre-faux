"""Reconstruit donnees/ à partir du classeur UCI « Online Retail II » (à lancer une seule fois).

    pip install pandas python-calamine CurrencyConverter duckdb pyarrow
    python scripts/preparer_donnees.py online_retail_II.xlsx

Le classeur vient de https://archive.ics.uci.edu/dataset/502/online+retail+ii (CC BY 4.0).
"""

import csv
import datetime as dt
import sys
from pathlib import Path

import duckdb
import pandas as pd
from currency_converter import CurrencyConverter  # taux publiés par la BCE

DONNEES = Path(__file__).resolve().parents[1] / "donnees"


def main(classeur: str) -> None:
    onglets = pd.read_excel(classeur, sheet_name=None, engine="calamine")
    morceaux = []
    for rang, table in enumerate(onglets.values()):
        table.columns = [
            "facture", "produit", "libelle", "quantite", "horodatage", "prix", "client", "pays",
        ]  # fmt: skip
        table["onglet"] = rang
        morceaux.append(table)
    brut = pd.concat(morceaux, ignore_index=True)
    brut["ordre"] = range(len(brut))
    for colonne in ("facture", "produit", "pays"):
        brut[colonne] = brut[colonne].astype(str)
    brut = brut.drop(columns=["libelle", "client"])

    con = duckdb.connect()
    con.register("brut", brut)
    doubles, montant = con.execute(
        """select count(*), round(sum(quantite * prix), 2) from brut
           where onglet = 0 and horodatage >= '2010-12-01'"""
    ).fetchone()
    print(f"Lignes livrées dans les deux onglets : {doubles} ({montant} GBP), gardées une fois")
    con.execute(
        f"""copy (
            select horodatage::date as jour, facture,
                   row_number() over (partition by facture order by ordre)::int as ligne,
                   produit, quantite::int as quantite, prix::decimal(12, 3) as prix,
                   horodatage::timestamp(0) as horodatage, pays
            from brut
            where not (onglet = 0 and horodatage >= '2010-12-01')
            order by horodatage, facture, ligne
        ) to '{DONNEES / "ventes.parquet"}' (format parquet, compression zstd, compression_level 19)"""
    )

    taux = CurrencyConverter()._rates["GBP"]
    with open(DONNEES / "taux_gbp_eur.csv", "w", newline="") as f:
        sortie = csv.writer(f, lineterminator="\n")
        sortie.writerow(["jour", "eur_pour_1_gbp"])
        for jour in sorted(taux):
            if dt.date(2009, 11, 15) <= jour <= dt.date(2011, 12, 31) and taux[jour]:
                sortie.writerow([jour.isoformat(), round(1 / float(taux[jour]), 6)])


if __name__ == "__main__":
    main(sys.argv[1])
