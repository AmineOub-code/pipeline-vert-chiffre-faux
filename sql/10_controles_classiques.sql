-- Niveau 1 : ce que l'on écrit d'habitude dans dbt ou Great Expectations.
-- Une ligne par contrôle. ok = false, ou une ligne sans réponse, déclenche une alerte.
with du_jour as (from ventes where jour_fichier = getvariable('jour')),
brut as (from brut_ventes where jour_fichier = getvariable('jour')),
b as (from bornes)
select 'champs obligatoires remplis' as controle,
       count(*) = 0 as ok, 'lignes incomplètes : ' || count(*) as detail
from brut
where facture is null or ligne is null or produit is null or quantite is null
   or prix is null or horodatage is null or pays is null
union all
select 'indicateur du jour présent', count(*) = 1, 'jours trouvés : ' || count(*)
from indicateurs_jour where jour = getvariable('jour') and ca_eur is not null
union all
select 'clé (facture, ligne) unique', count(*) = 0, 'clés en double : ' || count(*)
from (
    -- fenêtre de 7 jours : relire tout l'historique à chaque passage coûterait trop cher
    select facture, ligne from ventes
    where jour_fichier between getvariable('jour') - 7 and getvariable('jour')
    group by facture, ligne having count(*) > 1
)
union all
-- le test « relationships » de dbt
select 'pays présents dans le référentiel', count(*) = 0,
       coalesce('absent : ' || string_agg(distinct pays, ', '), 'aucun absent')
from brut anti join ref_pays using (pays)
union all
select 'prix dans les bornes', count(*) = 0, 'prix hors bornes : ' || count(*)
from du_jour, b where prix > b.prix_max
union all
select 'quantité dans les bornes', count(*) = 0, 'quantités hors bornes : ' || count(*)
from du_jour, b where abs(quantite) > b.quantite_max
union all
select 'nombre de lignes dans les bornes',
       count(d.facture) between any_value(b.lignes_min) and any_value(b.lignes_max),
       'lignes : ' || count(d.facture)
from b left join du_jour d on true
union all
-- « is distinct from » : une devise vide est une alerte aussi
select 'devise attendue', count(*) = 0, 'lignes dans une autre devise : ' || count(*)
from brut where devise is distinct from 'GBP'
union all
select 'taux de change récent', getvariable('jour') - max(jour) <= 4,
       'jours depuis le dernier taux : ' || (getvariable('jour') - max(jour))
from ref_taux where jour <= getvariable('jour');
