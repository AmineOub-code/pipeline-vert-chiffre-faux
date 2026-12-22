delete from indicateurs_jour where jour in (from jours_touches);
insert into indicateurs_jour
with lignes as (
    select * from ventes where jour_commande in (from jours_touches)
),
-- Prix habituel d'un produit : médiane des 28 jours précédents.
habituel as (
    select produit, median(prix) as prix from ventes
    where not est_retour
      and jour_fichier between getvariable('jour') - 28 and getvariable('jour') - 1
    group by produit
),
prix_du_jour as (
    select l.jour_commande as jour, exp(median(ln(l.prix / h.prix))) as indice
    from lignes l join habituel h using (produit)
    where not l.est_retour
    group by 1
)
select
    l.jour_commande as jour,
    sum(montant_eur) as ca_eur,
    count(distinct facture) filter (not est_retour) as commandes,
    ca_eur / nullif(commandes, 0) as panier_eur,
    coalesce(sum(montant_eur) filter (zone <> 'Royaume-Uni'), 0) as ca_export_eur,
    ca_export_eur / nullif(ca_eur, 0) as part_export,
    any_value(p.indice) as indice_prix,
    max(heure) as derniere_heure
from lignes l left join prix_du_jour p on p.jour = l.jour_commande
group by l.jour_commande;
