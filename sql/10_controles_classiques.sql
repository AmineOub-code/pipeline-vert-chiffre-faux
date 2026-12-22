-- Niveau 1 : ce que l'on écrit d'habitude dans dbt ou Great Expectations.
-- Une ligne par contrôle, ok = false déclenche une alerte.
with du_jour as (from ventes where jour_fichier = getvariable('jour')),
brut as (from brut_ventes where jour_fichier = getvariable('jour')),
b as (from bornes)
select 'champs obligatoires non nuls' as controle,
       count(*) = 0 as ok, count(*) || ' lignes incomplètes' as detail
from brut
where facture is null or ligne is null or produit is null or quantite is null
   or prix is null or horodatage is null or pays is null
union all
select 'indicateur du jour présent', count(*) = 1, count(*) || ' ligne pour ce jour'
from indicateurs_jour where jour = getvariable('jour') and ca_eur is not null
union all
select 'clé (facture, ligne) unique', count(*) = 0, count(*) || ' clés en double'
from (
    -- fenêtre de 7 jours : relire tout l'historique à chaque passage coûterait trop cher
    select facture, ligne from ventes
    where jour_fichier between getvariable('jour') - 7 and getvariable('jour')
    group by facture, ligne having count(*) > 1
)
union all
select 'prix dans les bornes', count(*) = 0, count(*) || ' prix hors bornes'
from du_jour, b where prix > b.prix_max
union all
select 'quantité dans les bornes', count(*) = 0, count(*) || ' quantités hors bornes'
from du_jour, b where abs(quantite) > b.quantite_max
union all
select 'nombre de lignes dans les bornes', count(*) between any_value(b.lignes_min) and any_value(b.lignes_max),
       count(*) || ' lignes'
from b left join du_jour on true
union all
select 'devise attendue', count(*) = 0, count(*) || ' lignes dans une autre devise'
from brut where devise <> 'GBP'
union all
select 'taux de change récent', getvariable('jour') - max(jour) <= 4,
       'taux vieux de ' || (getvariable('jour') - max(jour)) || ' jours'
from ref_taux where jour <= getvariable('jour');
