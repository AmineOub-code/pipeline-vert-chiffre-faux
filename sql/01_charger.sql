-- Rejouable : on efface le jour avant de le recharger.
-- Le motif ventes_<jour>*.csv lit tous les fichiers déposés pour ce jour.
delete from brut_ventes where jour_fichier = getvariable('jour');
insert into brut_ventes
select getvariable('jour'), parse_filename(filename), * exclude (filename)
from read_csv(
    getvariable('motif_ventes'), header = true, filename = true,
    auto_detect = false, delim = ',', quote = '"',
    columns = {
        'facture': 'varchar', 'ligne': 'integer', 'produit': 'varchar', 'quantite': 'integer',
        'prix': 'decimal(12, 3)', 'devise': 'varchar', 'horodatage': 'timestamp', 'pays': 'varchar'
    }
);

delete from manifeste where jour = getvariable('jour');
insert into manifeste
from read_csv(
    getvariable('motif_manifeste'), header = true, auto_detect = false, delim = ',',
    columns = {'jour': 'date', 'nb_lignes': 'bigint', 'montant_gbp': 'decimal(18, 3)'}
)
where jour = getvariable('jour');  -- un manifeste d'un autre jour ne compte pas
