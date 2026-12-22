-- Niveau 2 : le tableau de bord dit-il la même chose que le fichier reçu ?
-- Rien à demander à la source : on compare le début et la fin du pipeline.
with attendu as (
    -- ce que le nettoyage doit garder, recalculé sur le brut, sans jointure
    select count(*) as n, coalesce(sum(quantite * prix), 0) as gbp
    from brut_ventes
    where jour_fichier = getvariable('jour')
      and regexp_matches(produit, '^\d{5}[A-Za-z]{0,2}$') and prix > 0
),
livre as (
    select count(*) as n from ventes where jour_fichier = getvariable('jour')
),
publie as (
    select coalesce(sum(quantite * prix), 0) as gbp
    from ventes where jour_commande = getvariable('jour')
)
select 'aucune ligne perdue ou multipliée' as controle, livre.n = attendu.n as ok,
       'lignes gardées : ' || livre.n || ', attendues : ' || attendu.n as detail
from attendu, livre
union all
select 'montant publié = montant du fichier', abs(publie.gbp - attendu.gbp) < 0.01,
       'livres sterling publiées : ' || publie.gbp || ', dans le fichier : ' || attendu.gbp
from attendu, publie;
