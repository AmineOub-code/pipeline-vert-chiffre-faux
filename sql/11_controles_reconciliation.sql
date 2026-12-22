-- Niveau 2 : le chiffre livré est-il celui que la source annonce ?
with m as (from manifeste where jour = getvariable('jour')),
brut as (
    select count(*) as n, coalesce(sum(quantite * prix), 0) as gbp
    from brut_ventes where jour_fichier = getvariable('jour')
),
-- Ce que le nettoyage doit garder, recalculé sur le brut, sans jointure.
attendu as (
    select count(*) as n, coalesce(sum(quantite * prix), 0) as gbp
    from brut_ventes
    where jour_fichier = getvariable('jour')
      and regexp_matches(produit, '^\d{5}[A-Za-z]{0,2}$') and prix > 0
),
livre as (
    select count(*) as n, coalesce(sum(quantite * prix), 0) as gbp
    from ventes where jour_fichier = getvariable('jour')
),
publie as (
    select coalesce(sum(quantite * prix), 0) as gbp
    from ventes where jour_commande = getvariable('jour')
)
select 'lignes reçues = lignes annoncées' as controle, brut.n = m.nb_lignes as ok,
       brut.n || ' reçues, ' || m.nb_lignes || ' annoncées' as detail
from m, brut
union all
select 'montant reçu = montant annoncé', abs(brut.gbp - m.montant_gbp) < 0.01,
       brut.gbp || ' reçus, ' || m.montant_gbp || ' annoncés (GBP)'
from m, brut
union all
select 'aucune ligne perdue ou multipliée', livre.n = attendu.n,
       livre.n || ' livrées, ' || attendu.n || ' attendues'
from attendu, livre
union all
select 'tous les pays sont dans le référentiel', count(*) = 0,
       coalesce(string_agg(distinct pays, ', ') || ' absent', 'aucun absent')
from brut_ventes anti join ref_pays using (pays)
where jour_fichier = getvariable('jour')
union all
select 'montant du jour publié = montant du fichier', abs(publie.gbp - attendu.gbp) < 0.01,
       publie.gbp || ' publiés, ' || attendu.gbp || ' dans le fichier (GBP)'
from attendu, publie;
