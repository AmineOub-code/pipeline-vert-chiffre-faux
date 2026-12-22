-- Tables de l'entrepôt. Une ligne de ventes = une ligne de facture.
create table brut_ventes (
    jour_fichier date, fichier varchar, facture varchar, ligne integer, produit varchar,
    quantite integer, prix decimal(12, 3), devise varchar, horodatage timestamp, pays varchar
);

-- Manifeste : le total de contrôle que la source envoie avec chaque fichier.
create table manifeste (jour date, nb_lignes bigint, montant_gbp decimal(18, 3));

create table ref_pays (pays varchar, zone varchar);
create table ref_taux (jour date, eur_pour_1_gbp double);

create table ventes (
    jour_fichier date, jour_commande date, facture varchar, ligne integer, produit varchar,
    quantite integer, prix decimal(12, 3), montant_eur double, pays varchar, zone varchar,
    est_retour boolean, heure double
);

create table indicateurs_jour (
    jour date,
    -- publiés dans le tableau de bord
    ca_eur double, commandes bigint, panier_eur double, ca_export_eur double, part_export double,
    -- techniques : ils ne servent qu'aux contrôles
    indice_prix double, derniere_heure double
);
