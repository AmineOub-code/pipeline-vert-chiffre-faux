-- Jours à recalculer : ceux que ce fichier alimentait avant, plus ceux qu'il alimente maintenant.
create or replace temp table jours_touches as
select distinct jour_commande as jour from ventes where jour_fichier = getvariable('jour');

delete from ventes where jour_fichier = getvariable('jour');
insert into ventes
select
    b.jour_fichier,
    b.horodatage::date as jour_commande,
    b.facture, b.ligne, b.produit, b.quantite, b.prix,
    b.quantite * b.prix * t.eur_pour_1_gbp as montant_eur,
    b.pays, p.zone,
    b.facture like 'C%' as est_retour,
    hour(b.horodatage) + minute(b.horodatage) / 60 as heure
from brut_ventes b
join ref_pays p on p.pays = b.pays
-- dernier taux connu à la date de la commande (la BCE ne publie pas le week-end)
asof join ref_taux t on b.horodatage::date >= t.jour
where b.jour_fichier = getvariable('jour')
  -- ni frais de port, ni écritures comptables, ni lignes gratuites
  and regexp_matches(b.produit, '^\d{5}[A-Za-z]{0,2}$')
  and b.prix > 0;

insert into jours_touches
select distinct jour_commande from ventes where jour_fichier = getvariable('jour')
union select getvariable('jour');
