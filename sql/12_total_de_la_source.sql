-- Niveau 3 : le fichier reçu est-il celui que la source annonce ?
-- « left join » : si le total de contrôle manque, les deux contrôles échouent au lieu de disparaître.
with brut as (
    select count(*) as n, coalesce(sum(quantite * prix), 0) as gbp
    from brut_ventes where jour_fichier = getvariable('jour')
),
m as (from manifeste where jour = getvariable('jour'))
select 'lignes reçues = lignes annoncées' as controle,
       coalesce(brut.n = m.nb_lignes, false) as ok,
       'lignes reçues : ' || brut.n || ', annoncées : ' || coalesce(m.nb_lignes::varchar, 'aucun total') as detail
from brut left join m on true
union all
select 'montant reçu = montant annoncé',
       coalesce(abs(brut.gbp - m.montant_gbp) < 0.01, false),
       'livres sterling reçues : ' || brut.gbp || ', annoncées : ' || coalesce(m.montant_gbp::varchar, 'aucun total')
from brut left join m on true;
