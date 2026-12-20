#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Reprise des données de Jurabotec : Odoo 16 (is_jurabotec) => Odoo 20 (is_jurabotec20)
# Documentation : Documentation/migration-odoo/migration-is_jurabotec16-vers-is_jurabotec20.md
from migration_fonction import *
from psycopg2.extras import execute_values
import atexit
import subprocess


#** Paramètres ****************************************************************
db_src = "jurabotec16"
db_dst = "jurabotec20"
filestore = "/media/sf_dev_odoo/home/odoo/filestore"   # filestore d'Odoo sur ubuntu2604
#******************************************************************************


# ** Repartir de la base vierge à chaque lancement ****************************
# jurabotec20-vierge : base v20 avec is_jurabotec20 installé et les options des Paramètres de la v16, sans données
# Ni jurabotec20 ni jurabotec20-vierge ne doivent être ouvertes (Odoo arrêté) : sinon DROP / CREATE refusés
# Filestore : DROP DATABASE n'y touche pas => fichiers de la production copiés par rsync gardés ; fichiers de la base
# vierge ajoutés (cp --update=none : seuls les fichiers absents sont copiés, rien n'est écrasé ni supprimé ; rsync
# n'est pas installé sur ubuntu2604)
db_vierge = db_dst+'-vierge'
for SQL in ['DROP DATABASE IF EXISTS "%s"'%db_dst, 'CREATE DATABASE "%s" WITH TEMPLATE "%s"'%(db_dst,db_vierge)]:
    if subprocess.run(['psql','-d','postgres','-c',SQL]).returncode:
        sys.exit("Arrêt : %s refusé (Odoo arrêté ?)"%SQL)
if subprocess.run(['cp','-r','--update=none','%s/%s/.'%(filestore,db_vierge),'%s/%s/'%(filestore,db_dst)]).returncode:
    sys.exit("Arrêt : copie du filestore de %s refusée"%db_vierge)
#******************************************************************************

cnx_src,cr_src=GetCR(db_src)
cnx_dst,cr_dst=GetCR(db_dst)

# Heures de début et de fin, durée : affichées aussi en cas d'arrêt (sys.exit, erreur)
debut = datetime.now()
print("Début : %s"%debut.strftime('%d/%m/%Y %H:%M:%S'))
@atexit.register
def AfficherDuree():
    fin = datetime.now()
    print("Fin   : %s"%fin.strftime('%d/%m/%Y %H:%M:%S'))
    print("Durée : %s"%str(fin-debut).split('.')[0])


# ** res_partner et res_users *************************************************
# Copiés avec les ids de la source (6 064 partenaires, 27 utilisateurs dans jurabotec16)
# mobile (2 336 partenaires) et title (civilité, 20 partenaires) : supprimés d'Odoo en v20, remis par is_jurabotec20
# (civilité : res.partner.title => is.civilite, title => is_civilite)
# company_registry (2 partenaires, dont la société : « R.C.S. 810 944 835 ») : supprimé en v20, non repris
# Nouvelles colonnes en v20 : valeurs par défaut d'Odoo (autopost_bills, group_rfq et group_on sont obligatoires)
# Propriétés comptables (comptes, conditions de paiement, positions fiscales) : à reprendre avec la comptabilité
MigrationTable(db_src,db_dst,'res_partner_title','is_civilite')
# is_emplacement_charge_id (3 partenaires, WH/JURAWOOD) : emplacements pas encore repris (ids différents en v20),
# sinon « Enregistrement inexistant ou supprimé (stock.location(56,)) » sur la fiche => à reprendre avec le stock
MigrationTable(db_src,db_dst,'res_partner',rename={'title':'is_civilite'},exclure=['is_emplacement_charge_id'],default={
    'autopost_bills'  : 'ask',
    'group_rfq'       : 'default',
    'group_on'        : 'default',
    'suggest_based_on': '30_days',
    'suggest_days'    : 7,
    'suggest_percent' : 100,
})
MigrationTable(db_src,db_dst,'res_users')
MigrationTable(db_src,db_dst,'res_company_users_rel')

# Dernière connexion de chaque utilisateur (une ligne par utilisateur, Odoo ne garde que la dernière) :
# sans elle, le statut des utilisateurs est « Invité » au lieu de « Confirmé » (calculé d'après login_date)
MigrationTable(db_src,db_dst,'res_users_log')

# Type d'adresse « private » (adresse privée d'employé) supprimé en v17 => contact (1 partenaire)
cr_dst.execute("update res_partner set type='contact' where type='private'")
cnx_dst.commit()

# commercial_partner_id vide : un partenaire sans parent est son propre partenaire commercial
cr_dst.execute("update res_partner set commercial_partner_id=id where parent_id is null and commercial_partner_id is null")
cnx_dst.commit()

# complete_name n'existe pas en v16 => à calculer (même logique que _get_complete_name d'Odoo 20)
SQL="""
    update res_partner p set complete_name = case
        when p.parent_id is not null and not coalesce(p.is_company,false)
            then trim(coalesce(
                (select nullif(c.name,'') from res_partner c where c.id=p.commercial_partner_id),
                (select name from res_partner where id=p.parent_id),
                ''
            ) || ', ' || coalesce(p.name,''))
        else trim(coalesce(p.name,''))
    end;
"""
cr_dst.execute(SQL)
cnx_dst.commit()

# SIRET : colonne siret en v16 => identifiant FR_SIRET de additional_identifiers en v20 (47 partenaires, dont la société)
cr_src.execute("select id,replace(siret,' ','') siret from res_partner where coalesce(siret,'')<>''")
for row in cr_src.fetchall():
    cr_dst.execute("update res_partner set additional_identifiers=coalesce(additional_identifiers,'{}'::jsonb)||jsonb_build_object('FR_SIRET',%s::text) where id=%s",[row['siret'],row['id']])
cnx_dst.commit()

# Étiquettes des partenaires (distribution, menuiserie, SETT)
MigrationTable(db_src,db_dst,'res_partner_category')
MigrationTable(db_src,db_dst,'res_partner_res_partner_category_rel')

# Groupes : correspondance par nom d'identifiant externe
# Les groupes des modules absents en v20 (hr, project) sont ignorés ; is_vllm2odoo => is_llm2odoo (mêmes noms
# group_ia_recherche_generale et group_ia_admin, à installer avant le script) ; group_ia_gestionnaire_prompts (discussion
# is.chat.vllm, non reprise) ignoré
MigrationResGroups(db_src,db_dst)

# base.default_user supprimé en v19 : public et portaltemplate ont un id de moins en v20 (3 et 4 au lieu de 4 et 5)
# => les identifiants externes base pointent sur les ids de la source et l'ancien default (id 3) perd ses groupes
MigrationUtilisateursTechniques(db_src,db_dst)

# Création des articles : en v16, droit des administrateurs Ventes, Stock, Achats, Fabrication et Comptabilité ;
# en v20, seulement le nouveau groupe « Produits : Créer » => donné aux utilisateurs qui avaient ce droit en v16
MigrationCreationArticles(db_src,db_dst)
#******************************************************************************


# ** res_company **************************************************************
# Champs simples (nom, e-mail, téléphone, APE...) ; devise retrouvée par son code (EUR)
# Les liens vers d'autres tables (comptes, journaux, taxes, mise en page...) ont des ids différents : non repris ici
cr_dst.execute("select column_name from information_schema.columns where table_name='res_company' and column_name like '%%\\_id' and column_name<>'currency_id'")
exclure = [row['column_name'] for row in cr_dst.fetchall()]
MigrationDonneesTable(db_src,db_dst,'res_company',exclure=exclure)

# Vérification des TVA par VIES (activée en v16) : désactivée, sinon Odoo 20 vérifie tous les partenaires repris qui ont
# un n° de TVA (531, un appel à VIES toutes les 3 secondes, une seule transaction qui bloque les partenaires)
# => à réactiver après la bascule (Paramètres / Comptabilité) : les partenaires seront vérifiés au fil des modifications
cr_dst.execute("update res_company set vat_check_vies=false")
cnx_dst.commit()

# Adresse de la société dans les en-têtes, slogan (texte en v16, traduisible en v20) et pied de page (déjà traduisible)
cr_src.execute("select id,company_details,report_header,report_footer from res_company")
for row in cr_src.fetchall():
    for champ in ('company_details','report_header'):
        if row[champ]:
            cr_dst.execute("update res_company set "+champ+"=jsonb_build_object('en_US',%s::text,'fr_FR',%s::text) where id=%s",[row[champ],row[champ],row['id']])
    if row['report_footer']:
        cr_dst.execute("update res_company set report_footer=%s where id=%s",[json.dumps(row['report_footer']),row['id']])
cnx_dst.commit()

# URL utilisée par wkhtmltopdf pour charger les CSS et images des rapports : web.base.url (https://jurabotec20) n'est
# pas joignable depuis le serveur => PDF sans mise en page ; non écrasée si déjà présente (port ou hébergement différent)
cr_dst.execute("insert into ir_config_parameter (key,value) values ('report.url','http://localhost:8069') on conflict (key) do nothing")
cnx_dst.commit()

# Inscription libre fermée comme en v16 (b2b : sur invitation ; b2c par défaut en v20 : tout le monde peut se créer un
# compte portail depuis la page de connexion)
cr_src.execute("select value from ir_config_parameter where key='auth_signup.invitation_scope'")
row = cr_src.fetchone()
if row:
    cr_dst.execute("update ir_config_parameter set value=%s where key='auth_signup.invitation_scope'",[row['value']])
# Digest périodique (mail récapitulatif d'Odoo, hebdomadaire par défaut en v20, mensuel en v16) : désactivé
cr_dst.execute("update digest_digest set state='deactivated'")
cnx_dst.commit()

# Paiement en ligne des factures : coché par défaut en v20 ; aucun moyen de paiement activé en v16 => décoché
MigrationPaiementEnLigne(db_src,db_dst)

# SMS à la validation des livraisons : désactivé en v16, activé par défaut dans jurabotec20-vierge
MigrationConfirmationSms(db_src,db_dst)

# Compte bancaire de la société (IBAN de la facture) : res.bank supprimé en v20 => nom et BIC de la banque sur le compte
# clearing_label_id : nouvelle colonne obligatoire en v20 => libellé par défaut (base.clearing_label_all, aucun libellé pour la France)
# country_id : nouvelle colonne en v20 => pays du partenaire (même calcul qu'Odoo)
clearing_label_id = ExternalId2Id(cr_dst,'clearing_label_all',module='base',model='clearing.label')
MigrationTable(db_src,db_dst,'res_partner_bank',rename={
    'acc_number'          : 'account_number',
    'sanitized_acc_number': 'sanitized_account_number',
    'acc_holder_name'     : 'holder_name',
},default={'clearing_label_id': clearing_label_id})
cr_src.execute("select pb.id,b.name,b.bic from res_partner_bank pb join res_bank b on b.id=pb.bank_id")
for row in cr_src.fetchall():
    cr_dst.execute("update res_partner_bank set bank_name=%s,bank_bic=%s where id=%s",[row['name'],row['bic'],row['id']])
cr_dst.execute("update res_partner_bank b set country_id=p.country_id from res_partner p where p.id=b.partner_id and b.country_id is null")
# Compte de la société « fiable » (allow_out_payment, bouton « Envoyer de l'argent ») : en v20, une facture client ne
# peut plus être confirmée avec un compte de la société non fiable (contrôle absent en v16, compte non fiable en v16)
cr_dst.execute("update res_partner_bank set allow_out_payment=true where partner_id in (select partner_id from res_company)")
cnx_dst.commit()
#******************************************************************************


# ** Tables de paramétrage is_* ***********************************************
# Colonnes identiques en v16 et en v20, pas de lien vers les tables standard (sauf create_uid / write_uid)
tables=[
    "is_bareme_valobat",        #   4 lignes
    "is_bois",                  #  23 lignes
    "is_calculateur_operation", #  15 lignes
    "is_qualite_bois",          # 404 lignes
]
for table in tables:
    MigrationTable(db_src,db_dst,table)
#******************************************************************************


# ** Précisions décimales *****************************************************
# 2 décimales par défaut en v20 au lieu de 4 (quantités, prix) et 6 (volume) en v16 : volume d'une pièce arrondi
# (0,041769 => 0,04 m3), d'où prix contrat et volumes faux (P00872 : 4,00 € au lieu de 4,18 €, 20 m3 au lieu de 20,88)
# Avant les calculs qui lisent la précision « Product Unit » (quantity_product_uom des mouvements)
MigrationPrecisionsDecimales(db_src,db_dst)
#******************************************************************************


# ** Unités de mesure *********************************************************
# Copiées avec les ids de la v16 (34 unités) : les tables qui les utilisent se copient ensuite sans conversion
# Chaque unité est rattachée à la référence de son ancienne catégorie (mlinéaire => 1 m, Boite (1600) => 1600 Unités...)
# Identifiants externes uom.* repointés ; Pack de 6, Minutes, ml et KWH (absents de la v16) recréés en 35 à 38 ;
# barcode_rule.associated_uom_id converti (voir MigrationUnites)
MigrationUnites(db_src,db_dst)

# Unité « mètre » (id 19, 21 articles dont PRESTATION ML) : yard renommé en v16 (facteur 0,9144 m, Factur-X YRD)
# => vrai mètre (facteur 1), détachée de uom.product_uom_yard ; code Factur-X unique en v20 (MTR déjà pris par m) =>
# sans code (Factur-X : C62, unité) ; les quantités des documents ne changent pas (stockées
# dans l'unité du document), seules les conversions (2 lignes de vente de 2023) utilisaient le facteur du yard
# Vrai yard recréé archivé (39), comme les autres unités v20 absentes de la v16 (données noupdate d'account_edi_ubl_cii)
# Relançable : MigrationUnites remet le yard sur 19 (identifiant externe de la v16), corrigé ensuite ici
cr_dst.execute("select max(id)+1 as id from uom_uom")
yard_id = cr_dst.fetchone()['id']
SQL="""
    update uom_uom set relative_factor=1, factor=1, sequence=100, unece_code=null,
        name=jsonb_set(name,'{en_US}',to_jsonb(coalesce(name->>'fr_FR','mètre')))
    where id=19;
    insert into uom_uom (id, name, relative_uom_id, relative_factor, factor, parent_path, sequence, active, unece_code,
                         create_uid, create_date, write_uid, write_date)
    values (%(id)s, '{"en_US": "yd"}', 5, 0.9144, 0.9144, '5/'||%(id)s||'/', 91, false, 'YRD', 1, now(), 1, now());
    update ir_model_data set res_id=%(id)s where module='uom' and name='product_uom_yard';
    update barcode_rule set associated_uom_id=%(id)s where associated_uom_id=19;
    select setval('uom_uom_id_seq', (select max(id) from uom_uom));
"""
cr_dst.execute(SQL,{'id':yard_id})
# mlinéaire (id 27, unité maison) : pas de code Factur-X => LM (mètre linéaire de la recommandation 20 de l'UN/ECE)
cr_dst.execute("update uom_uom set unece_code='LM' where id=27")
cnx_dst.commit()
#******************************************************************************


# ** Articles *****************************************************************
# Catégories (67) : nom texte en v16, traduisible en v20 ; comptes des catégories : à reprendre avec la comptabilité
MigrationTableJsonb(db_src,db_dst,'product_category')
parent_store_compute(cr_dst,cnx_dst,'product_category','parent_id')

# Étiquettes (25) : couleur = n° de la palette d'Odoo (0 à 11) en v16, code hexadécimal en v20 => code de la palette
# v20 ($o-colors de web/static/src/scss/primary_variables.scss) ; 0 (sans couleur) => vide
MigrationTable(db_src,db_dst,'product_tag',exclure=['color'])
MigrationTable(db_src,db_dst,'product_tag_product_template_rel')
palette = ['#a2a2a2','#ee2d2d','#dc8534','#e8bb1d','#5794dd','#9f628f','#db8865','#41a9a2','#304be0','#ee2f8a','#61c36e','#9872e6']
cr_src.execute("select id, color from product_tag where color between 1 and 11")
execute_values(cr_dst,"update product_tag t set color=s.color from (values %s) as s(id, color) where s.id=t.id",
    [(r['id'],palette[r['color']]) for r in cr_src.fetchall()])
cnx_dst.commit()

# Attributs (Longueur, Traitement, Dimension) et valeurs (229) ; les 5 attributs d'exemple de la v20 sont remplacés
MigrationTable(db_src,db_dst,'product_attribute',default={'active':True})
MigrationTable(db_src,db_dst,'product_attribute_value',default={'active':True})

# Modèles d'articles (4 379)
# sale_delay : nombre en v16, jsonb en v20, toujours à 0 => non repris ; expense_policy => reinvoice_policy (tous à « no »)
# Nouvelles colonnes obligatoires en v20 : service_tracking, base_unit_count (valeurs par défaut d'Odoo)
MigrationTable(db_src,db_dst,'product_template',rename={'expense_policy':'reinvoice_policy'},exclure=['sale_delay'],
    default={'service_tracking':'no','base_unit_count':0})
# Type « Article stockable » (product) supprimé en v18 => consommable (consu) avec la case « Suivre l'inventaire » (is_storable)
cr_dst.execute("update product_template set is_storable=(type='product'), type=case when type='product' then 'consu' else type end")
# Suivi « none » supprimé en v20 (seulement lot et serial) => vide ; sinon « Wrong value for product.template.store_by: 'none' »
cr_dst.execute("update product_template set tracking=null where tracking='none'")
# Favoris : priority='1' en v16 => is_favorite en v20 (469 articles)
cr_src.execute("select id from product_template where priority='1'")
ids = [row['id'] for row in cr_src.fetchall()]
cr_dst.execute("update product_template set is_favorite=(id = any(%s))",[ids])
cnx_dst.commit()

# Variantes (10 000)
MigrationTable(db_src,db_dst,'product_product',default={'base_unit_count':0})
cr_dst.execute("update product_product p set is_favorite=t.is_favorite from product_template t where t.id=p.product_tmpl_id")
cnx_dst.commit()

# Attributs des articles et combinaisons des variantes
for table in [
    'product_attribute_product_template_rel',
    'product_template_attribute_line',
    'product_attribute_value_product_template_attribute_line_rel',
    'product_template_attribute_value',
    'product_variant_combination',
]:
    MigrationTable(db_src,db_dst,table)

# Prix de vente des variantes (lst_price) : calculé et stocké en v20 (prix du modèle + suppléments des attributs)
SQL="""
    update product_product p set lst_price = t.list_price + coalesce((
        select sum(v.price_extra)
        from product_variant_combination c join product_template_attribute_value v on v.id=c.product_template_attribute_value_id
        where c.product_product_id=p.id
    ),0)
    from product_template t where t.id=p.product_tmpl_id
"""
cr_dst.execute(SQL)
cnx_dst.commit()

# Coût des variantes (1 754 valeurs) et responsable des articles : propriétés en v16, champs jsonb par société en v20
MigrationIrPropertyJsonb(db_src,db_dst,'product.product','standard_price')
MigrationIrPropertyJsonb(db_src,db_dst,'product.template','responsible_id')

# Listes de prix (12) et lignes : toutes à prix fixe ; discount_policy supprimé en v20
# Lignes archivées (248) non reprises : plus d'archivage des lignes en v20, elles redeviendraient actives
MigrationTable(db_src,db_dst,'product_pricelist')
MigrationTable(db_src,db_dst,'product_pricelist_item',where="t.active")
# Groupes de pays des listes (3 : HEKIPIA 2025, HEKIPIA1, HEKIPIA 2026-2027 => Europe, même id en v16 et en v20) : liste
# par défaut des clients sans liste propre (182 partenaires français, dont HEKIPIA) ; non repris avant le 14/11/2026
# => « particulier 2026 » en v20 (prix à 0 sur CDE05341, retour de Frédéric)
MigrationTable(db_src,db_dst,'res_country_group_pricelist_rel')
# Ordre des listes : « sequence, id desc » en v16, « sequence, id » en v20 => à séquence égale, la v20 choisirait la plus
# ancienne (HEKIPIA 2025 au lieu de HEKIPIA 2026-2027) ; séquences renumérotées dans l'ordre de la v16
cr_src.execute("select id from product_pricelist order by sequence, id desc")
for sequence,row in enumerate(cr_src.fetchall(),start=1):
    cr_dst.execute("update product_pricelist set sequence=%s where id=%s",[sequence,row['id']])
cnx_dst.commit()
# Liste de prix des clients (5 872 partenaires) : propriété en v16, champ jsonb par société en v20
MigrationIrPropertyJsonb(db_src,db_dst,'res.partner','property_product_pricelist','specific_property_product_pricelist')

# Prix fournisseurs (745) : unité d'achat de l'article (uom_po_id, supprimé en v20) => unité du prix fournisseur (obligatoire)
MigrationTable(db_src,db_dst,'product_supplierinfo',default={'uom_id':1,'discount':0})
cr_src.execute("select s.id,t.uom_po_id from product_supplierinfo s join product_template t on t.id=s.product_tmpl_id")
for row in cr_src.fetchall():
    cr_dst.execute("update product_supplierinfo set uom_id=%s where id=%s",[row['uom_po_id'],row['id']])
cnx_dst.commit()

# Nomenclatures (429, dont 333 de type « Commande client » d'is_jurabotec20) : product_uom_id => uom_id
# Non repris (supprimés en v20) : consumption (toutes à « warning »), manual_consumption (33 lignes)
MigrationTable(db_src,db_dst,'mrp_bom',rename={'product_uom_id':'uom_id'})
MigrationTable(db_src,db_dst,'mrp_bom_line',rename={'product_uom_id':'uom_id'})
MigrationTable(db_src,db_dst,'mrp_bom_byproduct',rename={'product_uom_id':'uom_id'})

# Poste de travail « Poste 1 » et son opération « Opération 1 » (nomenclature 5) : copiés avec les ids de la v16, ressource
# du poste comprise (seule ressource de type « material » ; calendrier 1 = 40 heures/semaine, même id en v20)
# Non repris : default_capacity (1, supprimé en v20), costs_hour_account_id (vide, expense_account_id en v20),
# worksheet_* (supprimés en v20)
MigrationTable(db_src,db_dst,'resource_resource',where="resource_type='material'")
MigrationTable(db_src,db_dst,'mrp_workcenter')
MigrationTable(db_src,db_dst,'mrp_routing_workcenter')

# Tables is_* liées aux articles
for table in [
    'is_product_template_calculateur_operation',
    'is_qualite_bois_product_template_rel',
    'is_contrat_fournisseur',
    'is_contrat_fournisseur_ligne',
]:
    MigrationTable(db_src,db_dst,table)

# Ids des devises : ids de la v16 => ids de la v20 (EUR = 1 en v16, 126 en v20)
MigrationDevisesParCode(db_src,db_dst,['product_template','product_pricelist','product_pricelist_item','product_supplierinfo'])

# Identifiants externes : catégories renommées en v20 (product_category_all => product_category_goods...),
# attributs d'exemple de la v20 (pa_brand, pa_color...) supprimés
cr_src.execute("select name,res_id from ir_model_data where model='product.category'")
categories = {row['name']:row['res_id'] for row in cr_src.fetchall()}
MigrationIrModelData(db_src,db_dst,['product.category','product.attribute','product.pricelist'],correspondances={
    'product.category': {
        'product_category_goods'   : categories.get('product_category_all'),
        'product_category_expenses': categories.get('cat_expense'),
        'product_category_services': categories.get('product_category_1'),
    },
})

# A reprendre avec la comptabilité : taxes des articles (product_taxes_rel, product_supplier_taxes_rel : ids des taxes
# différents en v20), comptes des articles et des catégories
# A reprendre avec les pièces jointes : images, plans (product_template_is_plan_rel), FDS (product_template_is_fds_rel)
#******************************************************************************


# ** Configuration du stock ***************************************************
# Entrepôt, emplacements (60), types d'opérations (9), routes (7), règles (10) copiés avec les ids de la v16 (ids
# différents en v20 : WH/Stock = 8 en v16, 6 en v20) ; correspondance par rôle avec ceux créés par la v20 pour recaler
# ses références (société, emplacements par défaut, identifiants externes) ; types Contrôle qualité, Stockage et
# Correspondance de la v20 recréés (utilisés par l'entrepôt v20) ; séquences des types recalées sur la v16 (RCP, BL...)
# Emplacements vues Physical Locations, Partners, Virtual Locations (supprimés en v18) retirés
MigrationConfigurationStock(db_src,db_dst,correspondances_xmlids={'stock_location_inter_company':'stock_location_inter_wh'})
MigrationTable(db_src,db_dst,'stock_route_warehouse')
MigrationTable(db_src,db_dst,'stock_route_product')                               # routes des articles (4 428)
MigrationTable(db_src,db_dst,'stock_putaway_rule',default={'sublocation':'no'})   # règles de rangement (10)

# Emplacement des charges des partenaires (3, WH/JURAWOOD) : non repris avec les partenaires (emplacements pas encore là)
cr_src.execute("select id,is_emplacement_charge_id from res_partner where is_emplacement_charge_id is not null")
for row in cr_src.fetchall():
    cr_dst.execute("update res_partner set is_emplacement_charge_id=%s where id=%s",[row['is_emplacement_charge_id'],row['id']])
cnx_dst.commit()
#******************************************************************************


# ** Lots et stock ************************************************************
# Lots (5 714) : product_uom_id supprimé en v20
MigrationTable(db_src,db_dst,'stock_lot')
# Quants (16 597, dont 80 avec une quantité réservée : à vérifier avec la reprise des mouvements)
MigrationTable(db_src,db_dst,'stock_quant')
# Emplacement du lot (nouveau en v20, stocké) : l'emplacement de ses quantités positives s'il n'y en a qu'un (calcul d'Odoo)
SQL="""
    update stock_lot l set location_id=q.location_id
    from (
        select lot_id, min(location_id) as location_id from stock_quant
        where quantity>0 and lot_id is not null group by lot_id having count(distinct location_id)=1
    ) q
    where q.lot_id=l.id
"""
cr_dst.execute(SQL)
cnx_dst.commit()

# Règles de réapprovisionnement (370) : qty_to_order => qty_to_order_manual ; nouvelles colonnes obligatoires en v20 :
# valeurs par défaut d'Odoo ; vendor_id supprimé (même fournisseur que supplier_id)
# Non repris : qty_multiple (« Multiple » : unité en v20) : 2 règles à revoir (ROULEAU 330 POINTES par 20, EPICEA DU NORD 25*75 par 2)
MigrationTable(db_src,db_dst,'stock_warehouse_orderpoint',rename={'qty_to_order':'qty_to_order_manual'},default={
    'min_max_based_on'       : 'one_month',
    'min_max_based_on_factor': 100,
    'daily_demand'           : 0,
})

# Inventaires (module is_jurabotec20) et tables is_* du stock (charges, scans)
for table in [
    'is_inventaire',
    'stock_inventory',
    'stock_inventory_line',
    'is_creation_charge',
    'is_deplacement_charge',
    'is_scan_inventaire',
    'is_scan_inventaire_ligne',
    'is_scan_inventaire_ligne_stock_location_rel',
    'is_scan_deplacement_charge',
]:
    MigrationTable(db_src,db_dst,table)
#******************************************************************************


# ** Équipes commerciales *****************************************************
# 4 équipes (Ventes, et 3 archivées) : ids identiques pour les 3 standard ; eBay en plus en v16
MigrationTable(db_src,db_dst,'crm_team')
MigrationTable(db_src,db_dst,'crm_team_member')
MigrationTable(db_src,db_dst,'crm_tag')
MigrationIrModelData(db_src,db_dst,['crm.team'])
#******************************************************************************


# ** Conditions de paiement ***************************************************
# 17 conditions (10 standard en v20, ids différents pour certaines) copiées avec les ids de la v16, échéances converties
# au format v20 (voir MigrationConditionsPaiement) : utilisées par les commandes, sinon « Enregistrement manquant »
MigrationConditionsPaiement(db_src,db_dst)
# Conditions des clients (5 116) et des fournisseurs (97) : propriétés en v16, champs jsonb par société en v20
MigrationIrPropertyJsonb(db_src,db_dst,'res.partner','property_payment_term_id')
MigrationIrPropertyJsonb(db_src,db_dst,'res.partner','property_supplier_payment_term_id')
#******************************************************************************


# ** Ventes *******************************************************************
# Commandes (5 127) : aucune à l'état « done » (supprimé en v17) ; procurement_group_id => stock_reference (plus bas)
# document_tax_mode : obligatoire en v20, réglage de la société (prix hors taxe)
MigrationTable(db_src,db_dst,'sale_order',default={'document_tax_mode':'tax_excluded','locked':False})
# Lignes (21 048) : product_uom => product_uom_id ; customer_lead : décimal en v16, entier en v20, toujours à 0
# Taxes des lignes (account_tax_sale_order_line_rel) : avec la comptabilité (ids des taxes différents)
MigrationTable(db_src,db_dst,'sale_order_line',rename={'product_uom':'product_uom_id'},exclure=['customer_lead'],default={'customer_lead':0})
# Prix technique (nouveau, prix unitaire avant modification manuelle) et entrepôt de la ligne (stocké en v20)
cr_dst.execute("update sale_order_line set technical_price_unit=price_unit where technical_price_unit is null")
cr_dst.execute("update sale_order_line l set warehouse_id=o.warehouse_id from sale_order o where o.id=l.order_id")
cnx_dst.commit()
MigrationDevisesParCode(db_src,db_dst,['sale_order','sale_order_line'])

# Colis Hekipia (7 076) et composants (39 769)
MigrationTable(db_src,db_dst,'is_sale_order_colis')
MigrationTable(db_src,db_dst,'is_sale_order_colisage_composant')
#******************************************************************************


# ** Achats *******************************************************************
# Commandes (845) : notes => note ; état « done » (1 commande) => « purchase » verrouillée (locked)
MigrationTable(db_src,db_dst,'purchase_order',rename={'notes':'note'},default={'document_tax_mode':'tax_excluded','locked':False})
cr_dst.execute("update purchase_order set state='purchase', locked=true where state='done'")
cnx_dst.commit()
# Lignes (2 603) : product_uom => uom_id ; remise (nouvelle) à 0 ; prix technique = prix unitaire
MigrationTable(db_src,db_dst,'purchase_order_line',rename={'product_uom':'uom_id'},default={'discount':0})
SQL="""
    update purchase_order_line l set
        technical_price_unit   = l.price_unit,
        price_unit_product_uom = case when l.display_type is null then l.price_unit * pu.factor / lu.factor end,
        qty_to_invoice_raw     = l.product_qty - coalesce(l.qty_invoiced,0)
    from product_product p, product_template t, uom_uom pu, uom_uom lu
    where p.id=l.product_id and t.id=p.product_tmpl_id and pu.id=t.uom_id and lu.id=l.uom_id
"""
cr_dst.execute(SQL)
cnx_dst.commit()
MigrationTable(db_src,db_dst,'purchase_order_stock_picking_rel')
MigrationDevisesParCode(db_src,db_dst,['purchase_order','purchase_order_line'])
#******************************************************************************


# Les mises à jour qui suivent la copie se font sans contrôle des clés étrangères, comme la copie (MigrationTable) :
# PostgreSQL revérifie tous les liens d'une ligne modifiée deux fois dans la même transaction (ex : mouvement d'un OF
# pas encore copié) ; les liens orphelins sont contrôlés après le lancement
sans_controle = set()
def ControleCles(tables,actif):
    for table in tables:
        cr_dst.execute("alter table "+table+(" enable" if actif else " disable")+" trigger all")
        (sans_controle.discard if actif else sans_controle.add)(table)
    cnx_dst.commit()
@atexit.register
def RetablirControleCles():
    # Le script s'est arrêté (erreur) avant de réactiver les contrôles : réactivés avec une nouvelle connexion
    if sans_controle:
        cnx,cr = GetCR(db_dst)
        for table in sans_controle:
            cr.execute("alter table "+table+" enable trigger all")
        cnx.commit()
        print("Contrôles des clés étrangères réactivés : %s"%sorted(sans_controle))


# ** Fabrication **************************************************************
# Ordres de fabrication (268) : product_uom_id => uom_id ; date_planned_start / finished => date_start / date_finished
# (date_start obligatoire en v20) ; lot_producing_id => lot_producing_ids ; procurement_group_id => production_group_id
MigrationTable(db_src,db_dst,'mrp_production',rename={'product_uom_id':'uom_id'},default={'date_start':'1970-01-01'})
ControleCles(['mrp_production'],False)
cr_src.execute("select id, date_planned_start, date_planned_finished, date_start, date_finished, lot_producing_id, procurement_group_id, name from mrp_production")
productions = cr_src.fetchall()
cr_dst.execute("delete from mrp_production_stock_lot_rel; delete from mrp_production_group_rel; update mrp_production set production_group_id=null; delete from mrp_production_group;")
for p in productions:
    cr_dst.execute("update mrp_production set date_start=%s, date_finished=%s where id=%s",
        [p['date_start'] or p['date_planned_start'], p['date_finished'] or p['date_planned_finished'], p['id']])
    if p['lot_producing_id']:
        cr_dst.execute("insert into mrp_production_stock_lot_rel (mrp_production_id,stock_lot_id) values (%s,%s)",[p['id'],p['lot_producing_id']])
# Groupe de production (reliquats d'un même OF) : un par groupe d'approvisionnement de la v16 (même id, même nom)
cr_src.execute("select distinct g.id, g.name, g.create_uid, g.create_date, g.write_uid, g.write_date from procurement_group g join mrp_production p on p.procurement_group_id=g.id")
for g in cr_src.fetchall():
    cr_dst.execute("insert into mrp_production_group (id,name,create_uid,create_date,write_uid,write_date) values (%s,%s,%s,%s,%s,%s)",
        [g['id'],g['name'],g['create_uid'],g['create_date'],g['write_uid'],g['write_date']])
for p in productions:
    if p['procurement_group_id']:
        cr_dst.execute("update mrp_production set production_group_id=%s where id=%s",[p['procurement_group_id'],p['id']])
cnx_dst.commit()
ControleCles(['mrp_production'],True)
SetSequence(cr_dst,cnx_dst,'mrp_production_group')
#******************************************************************************


# ** Transferts et mouvements de stock ****************************************
# Transferts (10 837) : group_id => stock_reference (plus bas), date et immediate_transfer supprimés
MigrationTable(db_src,db_dst,'stock_picking')
# Retour de (return_id, nouveau en v20) : transfert d'origine des mouvements retournés (93 mouvements)
SQL="""
    update stock_picking p set return_id=r.picking_id
    from (
        select m.picking_id as id, min(om.picking_id) as picking_id
        from stock_move m join stock_move om on om.id=m.origin_returned_move_id
        where m.picking_id is not null and om.picking_id is not null group by m.picking_id
    ) r
    where r.id=p.id
"""

# Mouvements (41 091) : product_uom => uom_id ; quantity_done => quantity + picked (calculés plus bas avec les lignes) ;
# scrapped => is_scrap ; description_picking => description_picking_manual (libellé saisi, ex : ligne de commande)
# Non repris (supprimés en v20) : name, product_packaging_id, created_purchase_line_id, manual_consumption
MigrationTable(db_src,db_dst,'stock_move',rename={'product_uom':'uom_id','scrapped':'is_scrap','description_picking':'description_picking_manual'})

# Lignes de mouvement (42 789) : product_uom_id => uom_id ; qty_done (fait) et reserved_uom_qty (réservé) => quantity,
# picked si une quantité est faite (en v20, une seule quantité : réservée tant que picked est faux)
MigrationTable(db_src,db_dst,'stock_move_line',rename={'product_uom_id':'uom_id'})
ControleCles(['stock_picking','stock_move','stock_move_line'],False)
cr_dst.execute(SQL) # return_id des transferts (mouvements nécessaires)
cnx_dst.commit()
cr_src.execute("select id, qty_done, reserved_uom_qty from stock_move_line")
lignes = cr_src.fetchall()
execute_values(cr_dst,"""
    update stock_move_line l set
        quantity = case when s.qty_done<>0 then s.qty_done else s.reserved_uom_qty end,
        picked   = s.qty_done<>0
    from (values %s) as s(id, qty_done, reserved_uom_qty)
    where s.id=l.id
""",[(r['id'],r['qty_done'] or 0,r['reserved_uom_qty'] or 0) for r in lignes],page_size=5000)
cnx_dst.commit()
# Mouvements : quantité = quantité faite si le mouvement est fait, sinon somme de ses lignes (dans l'unité du mouvement)
cr_src.execute("select id, quantity_done from stock_move where state='done'")
execute_values(cr_dst,"""
    update stock_move m set quantity=s.quantity_done, picked=true
    from (values %s) as s(id, quantity_done) where s.id=m.id
""",[(r['id'],r['quantity_done'] or 0) for r in cr_src.fetchall()],page_size=5000)
SQL="""
    update stock_move m set
        quantity = coalesce((select sum(l.quantity * lu.factor / mu.factor)
                             from stock_move_line l join uom_uom lu on lu.id=l.uom_id where l.move_id=m.id),0),
        picked   = exists (select 1 from stock_move_line l where l.move_id=m.id and l.picked)
    from uom_uom mu
    where mu.id=m.uom_id and m.state<>'done'
"""
cr_dst.execute(SQL)
# Quantités dans l'unité de l'article (stockées en v20)
precision = "(select digits from decimal_precision where name='Product Unit')"
for table in ['stock_move','stock_move_line']:
    SQL="""
        update """+table+""" x set quantity_product_uom = round((x.quantity * xu.factor / pu.factor)::numeric, """+precision+""")
        from uom_uom xu, product_product p, product_template t, uom_uom pu
        where xu.id=x.uom_id and p.id=x.product_id and t.id=p.product_tmpl_id and pu.id=t.uom_id
    """
    cr_dst.execute(SQL)
cnx_dst.commit()
ControleCles(['stock_picking','stock_move','stock_move_line'],True)
MigrationTable(db_src,db_dst,'stock_move_move_rel')
MigrationTable(db_src,db_dst,'stock_move_line_consume_rel')
#******************************************************************************


# ** Valorisation des stocks **************************************************
# stock_valuation_layer (32 159 couches, supprimé en v20) => valeur du mouvement (stock_move.value) : somme des couches
# du mouvement, réévaluations comprises (négative pour une sortie, comme en v20) ; price_unit déjà repris avec le mouvement
# Entrées / sorties valorisées (is_in, is_out) calculées comme en v20 (voir MigrationValorisationStock)
# Couches sans mouvement (142 : modifications manuelles du coût, rien en comptabilité) : non reprises, le coût des
# articles est déjà repris (standard_price) ; méthode de coût standard partout (aucune propriété en v16)
MigrationValorisationStock(db_src,db_dst)
#******************************************************************************


# ** Groupes d'approvisionnement => références de stock ***********************
# procurement_group (5 633, supprimé en v20) => stock_reference (mêmes ids) et ses liens avec les mouvements, les
# commandes de vente et d'achat et les ordres de fabrication
MigrationTable(db_src,db_dst,'procurement_group','stock_reference')
cr_dst.execute("delete from stock_reference_move_rel; delete from stock_reference_sale_rel; delete from stock_reference_purchase_rel; delete from stock_reference_production_rel;")
liens = [
    ("stock_reference_move_rel",       "move_id",       "select id, group_id from stock_move where group_id is not null"),
    ("stock_reference_sale_rel",       "sale_id",       "select id, procurement_group_id from sale_order where procurement_group_id is not null union select sale_id, id from procurement_group where sale_id is not null"),
    ("stock_reference_purchase_rel",   "purchase_id",   "select id, group_id from purchase_order where group_id is not null"),
    ("stock_reference_production_rel", "production_id", "select id, procurement_group_id from mrp_production where procurement_group_id is not null"),
]
for table,colonne,SQL in liens:
    cr_src.execute(SQL)
    lignes = [tuple(row.values()) for row in cr_src.fetchall()]
    execute_values(cr_dst,"insert into "+table+" ("+colonne+",reference_id) values %s on conflict do nothing",lignes,page_size=5000)
    print("%s : %s liens"%(table,len(lignes)))
cnx_dst.commit()
#******************************************************************************


# ** Séquences ****************************************************************
# Commandes de vente (CDE), d'achat (P), lots, contrats fournisseurs, export compta, inventaires
for code in ['sale.order','purchase.order','stock.lot.serial','is.contrat.fournisseur','is.export.compta','is.inventaire']:
    cr_src.execute("select id from ir_sequence where code=%s order by id limit 1",[code])
    seq_src = cr_src.fetchone()
    cr_dst.execute("select id from ir_sequence where code=%s order by id limit 1",[code])
    seq_dst = cr_dst.fetchone()
    if seq_src and seq_dst:
        MigrationIrSequence(db_src,db_dst,id_src=seq_src['id'],id_dst=seq_dst['id'])
    else:
        print("Séquence %s : absente (source %s, destination %s)"%(code,seq_src,seq_dst))
#******************************************************************************


# ** Paramètres comptables ****************************************************
# Plan comptable (1 905 comptes), groupes de taxes, taxes (69), positions fiscales, journaux (10) de la v16 copiés avec
# leurs ids à la place de ceux créés par l10n_fr en v20 (ids différents) ; colonnes ajoutées par la v20 (codes Factur-X
# des taxes, comptes de stock...) reprises de l'enregistrement v20 équivalent ; références de la v20 recalées
# Voir Documentation/migration-odoo/migration-vers-odoo20.md § 3.7 et § 5.4

# Lignes v20 et correspondance par identifiant externe, avant la copie
avant, corr = {}, {}
for table,suffixes in [('account_account',[]),('account_tax_group',[]),('account_tax',['_TTC','_ttc']),('account_fiscal_position',[])]:
    avant[table], corr[table] = LireAvantCopie(db_src,db_dst,table,suffixes)
avant['account_journal'], _ = LireAvantCopie(db_src,db_dst,'account_journal')
# Journaux : pas d'identifiant externe en v16 => correspondance par code (FAC, OD, EXCH, CABA, BNK1, STJ), sinon par type
# s'il n'y en a qu'un (achats : FACTU en v16, FACTURE en v20)
cr_src.execute("select id,code,type from account_journal")
journaux_src = cr_src.fetchall()
corr['account_journal'] = {}
for j20 in avant['account_journal'].values():
    j16 = [j for j in journaux_src if j['code']==j20['code']] or [j for j in journaux_src if j['type']==j20['type']]
    if len(j16)==1 and j16[0]['id'] not in corr['account_journal']:
        corr['account_journal'][j16[0]['id']] = j20['id']
print("Journaux (id v16 : id v20) : %s"%corr['account_journal'])
inverse = {t:{id20:id_src for id_src,id20 in sorted(c.items(),reverse=True)} for t,c in corr.items()} # id v20 => id v16

# Tables de la v20 liées aux anciens comptes et taxes, sans équivalent repris
for table in [
    'account_tax_filiation_rel',                # taxes groupées (aucune)
    'account_fiscal_position_account',          # correspondances de comptes (aucune)
    'account_fiscal_position_account_tax_rel',  # recréées plus bas à partir de la v16
    'account_tax_alternatives',                 # recréées plus bas à partir de la v16
    'account_reconcile_model_line',             # modèles de rapprochement : format changé, pas de relevés bancaires
    'account_reconcile_model',
]:
    cr_dst.execute("delete from "+table)
cnx_dst.commit()

# Comptes : nom traduisible, code => code_store (par société), deprecated => active, société => account_account_res_company_rel
MigrationTableJsonb(db_src,db_dst,'account_account')
# Colonnes ajoutées par la v20 (description, comptes de stock...) d'abord : code_store et active sont posés juste après
CompleterColonnesV20(db_src,db_dst,'account_account',avant['account_account'],corr['account_account'],inverse)
cr_src.execute("select id,code,deprecated,company_id from account_account")
comptes = cr_src.fetchall()
cr_dst.execute("delete from account_account_res_company_rel")
execute_values(cr_dst,"""
    update account_account a set code_store=jsonb_build_object('1',s.code), active=not s.deprecated
    from (values %s) as s(id,code,deprecated) where s.id=a.id
""",[(row['id'],row['code'],bool(row['deprecated'])) for row in comptes],page_size=5000)
execute_values(cr_dst,"insert into account_account_res_company_rel (account_account_id,res_company_id) values %s",
    [(row['id'],row['company_id'] or 1) for row in comptes])
cnx_dst.commit()
parent_store_compute(cr_dst,cnx_dst,'account_account','parent_id') # hiérarchie des comptes (parent_path avec les ids v16)
MigrationTable(db_src,db_dst,'account_account_tax_default_rel')

# Groupes de taxes (société obligatoire en v20) et taxes : price_include => price_include_override (vide = réglage de la société)
MigrationTableJsonb(db_src,db_dst,'account_tax_group',default={'company_id':1})
CompleterColonnesV20(db_src,db_dst,'account_tax_group',avant['account_tax_group'],corr['account_tax_group'],inverse)
MigrationTableJsonb(db_src,db_dst,'account_tax')
# Colonnes ajoutées par la v20 (codes Factur-X, mentions) d'abord : price_include_override posé juste après,
# is_domestic recalculé avec les positions fiscales
CompleterColonnesV20(db_src,db_dst,'account_tax',avant['account_tax'],corr['account_tax'],inverse)
cr_src.execute("select id from account_tax where price_include")
cr_dst.execute("update account_tax set price_include_override=case when id = any(%s) then 'tax_included' end",[[row['id'] for row in cr_src.fetchall()]])
cnx_dst.commit()
# Lignes de répartition : invoice_tax_id / refund_tax_id => tax_id + document_type
MigrationTable(db_src,db_dst,'account_tax_repartition_line',default={'document_type':'invoice'})
cr_src.execute("select id,invoice_tax_id,refund_tax_id from account_tax_repartition_line")
execute_values(cr_dst,"""
    update account_tax_repartition_line r set tax_id=s.tax_id, document_type=s.document_type
    from (values %s) as s(id,tax_id,document_type) where s.id=r.id
""",[(row['id'],row['invoice_tax_id'] or row['refund_tax_id'],'invoice' if row['invoice_tax_id'] else 'refund') for row in cr_src.fetchall()])
cnx_dst.commit()

# Positions fiscales (4) ; correspondances de taxes (50) : en v20, portées par la taxe de remplacement
MigrationTableJsonb(db_src,db_dst,'account_fiscal_position')
CompleterColonnesV20(db_src,db_dst,'account_fiscal_position',avant['account_fiscal_position'],corr['account_fiscal_position'],inverse)
cr_src.execute("select position_id,tax_src_id,tax_dest_id from account_fiscal_position_tax where tax_dest_id is not null")
for row in cr_src.fetchall():
    cr_dst.execute("insert into account_fiscal_position_account_tax_rel (account_tax_id,account_fiscal_position_id) values (%s,%s) on conflict do nothing",[row['tax_dest_id'],row['position_id']])
    cr_dst.execute("insert into account_tax_alternatives (dest_tax_id,src_tax_id) values (%s,%s) on conflict do nothing",[row['tax_dest_id'],row['tax_src_id']])
cr_dst.execute("update account_tax t set is_domestic = not exists (select 1 from account_fiscal_position_account_tax_rel r where r.account_tax_id=t.id)")
cr_dst.execute("update account_fiscal_position set is_domestic=false")
cnx_dst.commit()

# Journaux (10) : alias de messagerie non repris ; modes de paiement des journaux
MigrationTableJsonb(db_src,db_dst,'account_journal',default={'invoice_reference_type':'invoice','invoice_reference_model':'odoo'})
cr_dst.execute("update account_journal set alias_id=null")
cnx_dst.commit()
CompleterColonnesV20(db_src,db_dst,'account_journal',avant['account_journal'],corr['account_journal'],inverse)
MigrationTable(db_src,db_dst,'account_payment_method_line')

# Étiquettes des comptes et des lignes de taxes (déclaration de TVA) : étiquettes de la v20, liens convertis par nom
MigrationEtiquettesTaxes(db_src,db_dst,[
    ('account_account_account_tag','account_account_id'),
    ('account_account_tag_account_tax_repartition_line_rel','account_tax_repartition_line_id'),
])

# Devises : EUR = 1 en v16, 126 en v20
MigrationDevisesParCode(db_src,db_dst,['account_account','account_journal'])

# Champs comptables de la société et valeurs par défaut (comptes clients / fournisseurs, comptes des catégories,
# journal de stock...) : valeur de la v16 (colonne de la société, propriété sans res_id), sinon valeur de la v20
# convertie par la correspondance (champs ajoutés en v20 : arrondis l10n_fr, acompte...), sinon vidée
tables_compta = {'account_account','account_tax','account_journal','account_fiscal_position','account_tax_group'}
colonnes_src = GetTypesChamps(cr_src,'res_company')
cr_src.execute("select * from res_company where id=1")
societe_src = cr_src.fetchone()
cr_dst.execute("select * from res_company where id=1")
societe_dst = cr_dst.fetchone()
for colonne,ref in GetClesEtrangeres(cr_dst,'res_company').items():
    if ref in tables_compta:
        valeur = societe_src[colonne] if colonne in colonnes_src else inverse.get(ref,{}).get(societe_dst[colonne])
        cr_dst.execute("update res_company set "+colonne+"=%s where id=1",[valeur])
SQL="""
    select d.id, f.model, f.name, f.relation, d.json_value
    from ir_default d join ir_model_fields f on f.id=d.field_id
    where f.relation in ('account.account','account.journal','account.tax','account.fiscal.position')
"""
cr_dst.execute(SQL)
for row in cr_dst.fetchall():
    cr_src.execute("""
        select p.value_reference from ir_property p join ir_model_fields f on f.id=p.fields_id
        where f.model=%s and f.name=%s and p.res_id is null and p.value_reference is not null
    """,[row['model'],row['name']])
    prop = cr_src.fetchone()
    valeur = int(prop['value_reference'].split(',')[1]) if prop else inverse.get(row['relation'].replace('.','_'),{}).get(json.loads(row['json_value']))
    if valeur:
        cr_dst.execute("update ir_default set json_value=%s where id=%s",[json.dumps(valeur),row['id']])
    else:
        cr_dst.execute("delete from ir_default where id=%s",[row['id']])
cnx_dst.commit()

# Propriétés par enregistrement (ir_property en v16 => colonnes jsonb par société en v20)
MigrationIrPropertyJsonb(db_src,db_dst,'res.partner','property_account_receivable_id')
MigrationIrPropertyJsonb(db_src,db_dst,'res.partner','property_account_payable_id')
MigrationIrPropertyJsonb(db_src,db_dst,'res.partner','property_account_position_id')   # 16 partenaires
MigrationIrPropertyJsonb(db_src,db_dst,'product.template','property_account_income_id')
MigrationIrPropertyJsonb(db_src,db_dst,'product.template','property_account_expense_id')
MigrationIrPropertyJsonb(db_src,db_dst,'product.category','property_account_income_categ_id')   # 54 catégories
MigrationIrPropertyJsonb(db_src,db_dst,'product.category','property_account_expense_categ_id')  # 49 catégories

# Taxes des articles, des lignes de commande de vente et d'achat (ids des taxes de la v16)
for table in ['product_taxes_rel','product_supplier_taxes_rel','account_tax_sale_order_line_rel','account_tax_purchase_order_line_rel']:
    MigrationTable(db_src,db_dst,table)

# Modèles de rapprochement bancaire (jamais utilisés : aucun relevé bancaire en v16), ceux de la v20 supprimés plus haut
# « Frais bancaires » (bouton de contre-passation, compte 627800) => modèle manuel (rule_type reco_model)
# « Factures totalement / partiellement réconciliées » (invoice_matching, supprimé en v20) : non repris, le rapprochement
# avec les factures est intégré aux relevés en v20 (une règle matching_rule doit être automatique)
MigrationTableJsonb(db_src,db_dst,'account_reconcile_model',default={'trigger':'manual','payment_tolerance':0})
MigrationTableJsonb(db_src,db_dst,'account_reconcile_model_line')
cr_dst.execute("delete from account_reconcile_model where rule_type<>'writeoff_button'") # lignes supprimées en cascade
cr_dst.execute("update account_reconcile_model set rule_type='reco_model', trigger='manual'")
cnx_dst.commit()

# Identifiants externes des modèles repris (journaux : par la correspondance par code, sans identifiant en v16)
MigrationIrModelData(db_src,db_dst,['account.account','account.tax.group','account.tax','account.fiscal.position'])
cr_dst.execute("select id,res_id from ir_model_data where model='account.journal'")
for row in cr_dst.fetchall():
    id16 = inverse['account_journal'].get(row['res_id'])
    if id16:
        cr_dst.execute("update ir_model_data set res_id=%s where id=%s",[id16,row['id']])
    else:
        cr_dst.execute("delete from ir_model_data where id=%s",[row['id']])
cr_dst.execute("delete from ir_model_data where model in ('account.reconcile.model','account.reconcile.model.line')")
cnx_dst.commit()
#******************************************************************************


# ** Pièces comptables ********************************************************
# 5 593 pièces (2 751 factures, 43 avoirs, 4 factures fournisseurs, 2 793 pièces de paiement), 33 407 lignes
# v16 : aucune pièce « à vérifier », aucune extourne (storno), aucune comptabilisation automatique, aucun litige (blocked)
# to_check => review_state ; payment_id => origin_payment_id (après la copie des paiements) ; document_tax_mode :
# obligatoire pour les factures et avoirs, vide pour les autres pièces (comme _compute_document_tax_mode)
MigrationTable(db_src,db_dst,'account_move',default={'review_state':'no_review','document_tax_mode':'tax_excluded'})
SQL="""
    update account_move set
        amount_untaxed_in_currency_signed = amount_untaxed_signed,
        invoice_currency_rate = 1,
        document_tax_mode = case when move_type in ('out_invoice','out_refund','out_receipt','in_invoice','in_refund','in_receipt')
                                 then (select account_price_include from res_company c where c.id=account_move.company_id) end
"""
cr_dst.execute(SQL)
cnx_dst.commit()

# Lignes : display_type déjà renseigné en v16 ; invoice_date stockée sur la ligne en v20
MigrationTable(db_src,db_dst,'account_move_line')
cr_dst.execute("update account_move_line l set invoice_date=m.invoice_date from account_move m where m.id=l.move_id")
cnx_dst.commit()
MigrationTable(db_src,db_dst,'account_move_line_account_tax_rel')
MigrationEtiquettesTaxes(db_src,db_dst,[('account_account_tag_account_move_line_rel','account_move_line_id')])

# Lettrages
MigrationTable(db_src,db_dst,'account_full_reconcile')
MigrationTable(db_src,db_dst,'account_partial_reconcile')

# Paiements (2 793) : nom, date, journal, société et mémo portés par la pièce en v16 ; état : draft / canceled selon la
# pièce, sinon comme Odoo 20 (_compute_state) : reconciled si les lignes de liquidité sont soldées, sinon paid
MigrationTable(db_src,db_dst,'account_payment',default={'company_id':1,'date':'2000-01-01','journal_id':1,'state':'draft'})
SQL="""
    update account_payment p set
        name       = m.name,
        date       = m.date,
        journal_id = m.journal_id,
        company_id = m.company_id,
        memo       = m.ref,
        currency_id = m.currency_id,
        commercial_partner_id = (select commercial_partner_id from res_partner r where r.id=p.partner_id),
        amount_company_currency_signed = case when p.payment_type='outbound' then -m.amount_total_signed else m.amount_total_signed end,
        is_sent    = false,
        state = case
            when m.state='draft'  then 'draft'
            when m.state='cancel' then 'canceled'
            when coalesce((
                select sum(l.amount_residual) from account_move_line l join account_journal j on j.id=m.journal_id
                where l.move_id=m.id and l.account_id=coalesce(p.outstanding_account_id,j.default_account_id)
            ),0)=0 then 'reconciled'
            else 'paid'
        end
    from account_move m
    where m.id=p.move_id
"""
cr_dst.execute(SQL)
cnx_dst.commit()

# Pièce de chaque paiement : payment_id de la pièce en v16 => origin_payment_id
cr_src.execute("select id,payment_id from account_move where payment_id is not null")
execute_values(cr_dst,"update account_move m set origin_payment_id=s.payment_id from (values %s) as s(id,payment_id) where s.id=m.id",
    [(row['id'],row['payment_id']) for row in cr_src.fetchall()])
cnx_dst.commit()

# Factures réglées par chaque paiement (invoice_ids du paiement) : d'après les lettrages de la v16
cr_dst.execute("delete from account_move__account_payment")
SQL="""
    select distinct l_facture.move_id invoice_id, m.payment_id
    from account_partial_reconcile r
    join account_move_line ld on ld.id=r.debit_move_id
    join account_move_line lc on lc.id=r.credit_move_id
    join account_move m on m.id in (ld.move_id,lc.move_id) and m.payment_id is not null
    join account_move_line l_facture on l_facture.id in (ld.id,lc.id) and l_facture.move_id<>m.id
    join account_move f on f.id=l_facture.move_id and f.move_type<>'entry'
"""
cr_src.execute(SQL)
execute_values(cr_dst,"insert into account_move__account_payment (invoice_id,payment_id) values %s on conflict do nothing",
    [(row['invoice_id'],row['payment_id']) for row in cr_src.fetchall()])
cnx_dst.commit()

# Paiements « paid » => « reconciled » comme Odoo 20 (_compute_state) quand le compte d'attente n'est pas un compte de
# trésorerie et que toutes les factures réglées par le paiement sont payées
SQL="""
    update account_payment p set state='reconciled'
    from account_journal j
    where j.id=p.journal_id and p.state='paid'
    and (select account_type from account_account a where a.id=coalesce(p.outstanding_account_id,j.default_account_id))<>'asset_cash'
    and exists (select 1 from account_move__account_payment r where r.payment_id=p.id)
    and not exists (select 1 from account_move__account_payment r join account_move f on f.id=r.invoice_id
                    where r.payment_id=p.id and f.payment_state<>'paid')
"""
cr_dst.execute(SQL)
cnx_dst.commit()

# Pièce jointe principale des pièces (323) : vidée tant que les pièces jointes ne sont pas reprises (elle pointerait sur
# une pièce jointe absente ou sur une autre pièce jointe de la v20) => à remettre avec les pièces jointes
cr_dst.execute("update account_move set message_main_attachment_id=null")
cnx_dst.commit()

# Liens avec les commandes : lignes de commande de vente => lignes de factures, commandes d'achat => factures
MigrationTable(db_src,db_dst,'sale_order_line_invoice_rel')
MigrationTable(db_src,db_dst,'account_move_purchase_order_rel')

# Devises : EUR = 1 en v16, 126 en v20
MigrationDevisesParCode(db_src,db_dst,['account_move','account_move_line','account_payment','account_partial_reconcile','account_full_reconcile'])

# Export compta (119 exports, 10 565 lignes) et éco-contribution Valobat des factures (42)
# Pièces jointes des exports (is_export_compta_attachment_rel) : avec les pièces jointes
for table in ['is_export_compta','is_export_compta_ligne','is_account_move_valobat']:
    MigrationTable(db_src,db_dst,table)
#******************************************************************************


# ** Filtres favoris **********************************************************
# 39 filtres (dont 34 liés à une action) ; actions retrouvées par identifiant externe, is_jurabotec => is_jurabotec20
# Actions supprimées en v20 : stock.dashboard_open_quants (Analyse / Emplacements) => stock.stock_quant_action (action
# ouverte par ce menu en v20) ; sale.action_orders_to_invoice (menu « Commandes à facturer » supprimé) et
# product.product_normal_action_sell (menu des variantes supprimé) : sans action, plus par défaut
# Identifiants is_jurabotec.* : seulement la structure du module (vues, menus, actions...), recréée par is_jurabotec20
MigrationIrFilters(db_src,db_dst,modules={'is_jurabotec':'is_jurabotec20'},actions={'stock.dashboard_open_quants':'stock.stock_quant_action'})
#******************************************************************************


# ** Serveurs de mail *********************************************************
# 7 serveurs OVH (ssl0.ovh.net, 465, ssl), un par boîte, choisis par from_filter (bd : domaine jurabotec.com,
# lbouveret : sans filtre), mots de passe compris ; même structure en v20
# Toujours archivés (la v16 reste en production jusqu'à la bascule : aucun mail réel envoyé aux clients) ;
# désarchivés à la main par le client après la mise en production
MigrationTable(db_src,db_dst,'ir_mail_server',expressions={'active': "false"})

# Serveurs de réception (8 boîtes IMAP OVH, ssl0.ovh.net, 993 : Odoo Jurabotec, tache, be, info, compta, fb, jfblondeau,
# Laetitia), mots de passe compris ; même structure en v20 (fetchmail fusionné dans mail)
# Toujours archivés, comme les serveurs d'envoi : sinon la v20 relève les boîtes de la v16 encore en production (mails
# rangés dans la v20 et absents de la v16) ; désarchivés à la bascule
# object_id (modèle des enregistrements créés : project.task pour « tache ») : ids de ir_model différents en v20 =>
# retrouvé par le nom du modèle
MigrationTable(db_src,db_dst,'fetchmail_server',expressions={'active': "false"})
cr_src.execute("select f.id, m.model from fetchmail_server f join ir_model m on m.id=f.object_id")
for row in cr_src.fetchall():
    cr_dst.execute("update fetchmail_server set object_id=(select id from ir_model where model=%s) where id=%s",[row['model'],row['id']])
cnx_dst.commit()
#******************************************************************************


# ** Recherche générale par IA (is_vllm2odoo => is_llm2odoo) ******************
# is_llm2odoo doit être installé dans jurabotec20 avant le script (sinon étape ignorée)
# Configuration du serveur VLLM de la société, recherches (18) et leur séquence ; model_id : ids de ir_model différents
# en v20 => retrouvé par le nom du modèle ; type de vue « tree » => « list » ; discussion is.chat.vllm (1) non reprise
if GetChamps(cr_dst,'is_search_general'):
    cr_src.execute("select id, is_vllm_url, is_vllm_api_key, is_vllm_model, is_vllm_temperature, is_vllm_max_tokens from res_company")
    for row in cr_src.fetchall():
        cr_dst.execute("""
            update res_company set is_vllm_url=%(is_vllm_url)s, is_vllm_api_key=%(is_vllm_api_key)s,
                is_vllm_model=%(is_vllm_model)s, is_vllm_temperature=%(is_vllm_temperature)s,
                is_vllm_max_tokens=%(is_vllm_max_tokens)s
            where id=%(id)s
        """,row)
    MigrationTable(db_src,db_dst,'is_search_general',exclure=['filter_id','message_main_attachment_id'])
    cr_dst.execute("update is_search_general s set model_id=(select m.id from ir_model m where m.model=s.model_name)")
    cr_dst.execute("update is_search_general set view_type='list' where view_type='tree'")
    cnx_dst.commit()
    cr_src.execute("select id from ir_sequence where code='is.search.general' order by id limit 1")
    seq_src = cr_src.fetchone()
    cr_dst.execute("select id from ir_sequence where code='is.search.general' order by id limit 1")
    seq_dst = cr_dst.fetchone()
    if seq_src and seq_dst:
        MigrationIrSequence(db_src,db_dst,id_src=seq_src['id'],id_dst=seq_dst['id'])
else:
    print("is_llm2odoo non installé dans %s : recherche générale par IA non reprise"%db_dst)
#******************************************************************************


# ** Pièces jointes ***********************************************************
# Le filestore de production (odoo.jurabotec.com) est copié par rsync directement dans le filestore de jurabotec20
# => données seulement, store_fname conservé (copier_fichiers=False) ; ids de la v16 conservés (garder_ids)
# Repris : factures (3 267), commandes de vente (2 196, et 17 signatures) et d'achat (373), plans et FDS des articles,
# pièces jointes des articles, des variantes, des partenaires et du transfert, exports compta (113), images des
# articles et des partenaires
# Non repris : pièces jointes techniques (vues, menus, icônes de paiement, tableaux de bord, langues, favicon), modèles
# de mail, invitations des événements, discussions, brouillons de mails, courrier, et 8 pièces jointes d'articles sans
# enregistrement (ni res_id, ni plan, ni FDS)
modeles = ('account.move','sale.order','purchase.order','product.template','product.product','res.partner',
           'is.export.compta','stock.picking')
cr_dst.execute("delete from ir_attachment where res_model in %s",[modeles]) # pièces jointes de test de la v20
cnx_dst.commit()
where = """
    res_model in ('account.move','sale.order','purchase.order','product.template','product.product','res.partner',
                  'is.export.compta','stock.picking')
    and coalesce(res_field,'') in ('','signature','image_1920','image_1024','image_512','image_256','image_128')
    and (coalesce(res_id,0)<>0 or id in (select attachment_id from product_template_is_plan_rel
                                          union select attachment_id from product_template_is_fds_rel))
"""
ids_pj = MigrationPiecesJointes(db_src,db_dst,where,copier_fichiers=False,garder_ids=True)

# Pièces jointes orphelines (enregistrement supprimé en v16, ex. PDF de l'achat 1 et de la vente 3) : supprimées, sinon
# erreur à la lecture de res_name (même oubli que la migration ACPL, 20/12/2026) ; les plans et FDS (res_id vide) gardés
for modele in modeles:
    table = modele.replace('.','_')
    cr_dst.execute("delete from ir_attachment a where a.res_model=%s and coalesce(a.res_id,0)<>0 and not exists (select 1 from "+table+" t where t.id=a.res_id)",[modele])
    if cr_dst.rowcount:
        print("pièces jointes orphelines supprimées (%s) : %s"%(modele,cr_dst.rowcount))
cnx_dst.commit()

# Plans et FDS des articles (Many2many) et pièces jointes des exports compta (mêmes ids)
for table in ['product_template_is_plan_rel','product_template_is_fds_rel','is_export_compta_attachment_rel']:
    MigrationTable(db_src,db_dst,table)

# Pièce jointe principale des factures (325) ; supprimée en v20 sur les commandes, les articles et les partenaires
cr_src.execute("select id, message_main_attachment_id from account_move where message_main_attachment_id is not null")
execute_values(cr_dst,"update account_move m set message_main_attachment_id=s.attachment_id from (values %s) as s(id, attachment_id) where s.id=m.id",
    [(row['id'],ids_pj[row['message_main_attachment_id']]) for row in cr_src.fetchall() if row['message_main_attachment_id'] in ids_pj])
cnx_dst.commit()

# Ids qui auraient changé (collision avec les pièces jointes techniques de la v20) : remplacés partout
RemplacerIdsPiecesJointes(db_dst,ids_pj)

# Plans ajoutés sur un article pas encore enregistré (42, sans res_id) : rattachés à leur article
RattacherPiecesJointes(db_dst,[
    ('product_template_is_plan_rel','product_id','product.template'),
    ('product_template_is_fds_rel' ,'product_id','product.template'),
])

# PDF des factures et avoirs clients validés (2 785) : en v16, gardés par le rapport (attachment, nommés FAC_2026_00773.pdf)
# En v20, PDF officiel = pièce jointe du champ invoice_pdf_report_file (envoi, portail, téléchargement : pas régénéré)
SQL="""
    update ir_attachment a set res_field='invoice_pdf_report_file'
    from account_move m
    where a.res_model='account.move' and a.res_id=m.id and a.res_field is null
    and m.move_type in ('out_invoice','out_refund') and m.state='posted' and a.name=replace(m.name,'/','_')||'.pdf'
"""
cr_dst.execute(SQL)
cnx_dst.commit()
#******************************************************************************


# ** Projets ******************************************************************
# 8 projets, 50 tâches, 46 étapes (4 de projets, 42 étapes personnelles des utilisateurs), copiés avec les ids de la v16
# (la tâche « Bienvenue » et les étapes personnelles créées à l'installation de project sont remplacées)
# Même méthode que Dynamic Motion (migration-odoo-dynamicmotion-16-vers-20.py)
# Étapes des projets (project_project_stage) : mêmes ids et identifiants externes en v16 et en v20 => non reprises
# Projets : analytic_account_id => account_id (vide) ; rating_*, partner_email / partner_phone, allow_subtasks : supprimés
MigrationTable(db_src,db_dst,'project_project',rename={'analytic_account_id':'account_id'},default={'is_template':False})
# Alias e-mail des projets (obligatoire ; 8, dont « task » de l'ICPE) : ids de la v16 absents en v20 => recréés
MigrationMailAlias(db_src,db_dst,'project_project')
# Étapes des tâches : auto_validation_kanban_state renommé ; légendes et description supprimées ; évaluations désactivées
MigrationTable(db_src,db_dst,'project_task_type',rename={'auto_validation_kanban_state':'auto_validation_state'},default={
    'rating_active'       : False,
    'rating_status'       : 'stage',
    'rating_status_period': 'monthly',
})
MigrationTable(db_src,db_dst,'project_task_type_rel')
# Tâches : planned_hours => allocated_hours ; date_deadline : date => date-heure ; state (obligatoire en v20) d'après
# kanban_state et is_closed de la v16 (même correspondance que la migration d'Odoo 17) : en cours, changements demandés
# (bloqué), approuvé (prêt), fait (étape fermée)
MigrationTable(db_src,db_dst,'project_task',rename={'planned_hours':'allocated_hours'},default={
    'state'                : '01_in_progress',
    'display_in_project'   : True,
    'is_template'          : False,
    'has_template_ancestor': False,
})
cr_src.execute("select id,kanban_state,is_closed from project_task")
for row in cr_src.fetchall():
    state = '1_done' if row['is_closed'] else {'blocked':'02_changes_requested','done':'03_approved'}.get(row['kanban_state'],'01_in_progress')
    cr_dst.execute("update project_task set state=%s where id=%s",[state,row['id']])
cnx_dst.commit()
MigrationTable(db_src,db_dst,'project_task_user_rel')        # assignés et étape personnelle de chacun
MigrationTable(db_src,db_dst,'project_favorite_user_rel')
MigrationTable(db_src,db_dst,'project_update')
# access_mode : nouvelle colonne obligatoire ; en v16, un collaborateur du portail pouvait modifier les tâches => edit
MigrationTable(db_src,db_dst,'project_collaborator',default={'access_mode':'edit'})
#******************************************************************************


# ** Agenda *******************************************************************
# Même méthode que Dynamic Motion (migration-odoo-dynamicmotion-16-vers-20.py)
# Calendriers des utilisateurs (nouveaux en v20) : chaque utilisateur interne a son calendrier principal
# (calendar_calendar et calendar_user propriétaire), créé avec l'utilisateur (_generate_primary_calendar) ; les
# utilisateurs copiés en SQL n'en ont pas => créés comme le fait Odoo, puis primary_calendar_id recalculé
cr_dst.execute("select value from ir_config_parameter where key='calendar.default_privacy'")
res = cr_dst.fetchone()
confidentialite = res['value'] if res else 'public'
cr_dst.execute("""
    select u.id, p.name from res_users u join res_partner p on p.id=u.partner_id
    where not u.share and not exists (select 1 from calendar_user c where c.user_id=u.id and c.is_primary and c.access_role='owner')
""")
for row in cr_dst.fetchall():
    cr_dst.execute("insert into calendar_calendar (name,calendar_default_privacy,create_uid,write_uid,create_date,write_date) values (%s,%s,1,1,now(),now()) returning id",[row['name'],confidentialite])
    cr_dst.execute("""
        insert into calendar_user (calendar_id,user_id,name,access_role,is_primary,is_filter_active,is_filter_checked,create_uid,write_uid,create_date,write_date)
        values (%s,%s,%s,'owner',true,true,true,1,1,now(),now())
    """,[cr_dst.fetchone()['id'],row['id'],row['name']])
cr_dst.execute("update res_users u set primary_calendar_id=c.calendar_id from calendar_user c where c.user_id=u.id and c.is_primary and c.access_role='owner'")
cnx_dst.commit()

# 162 rendez-vous et leurs participants, ids de la v16 ; aucun lié à un enregistrement, aucune récurrence, aucun rappel
# ni filtre (personnes suivies) ; rappels (calendar_alarm) : mêmes ids et identifiants externes en v16 et en v20
# google_id, need_sync : synchronisation Google jamais utilisée
MigrationTable(db_src,db_dst,'calendar_event',default={'is_draft':False})
MigrationTable(db_src,db_dst,'calendar_attendee')
MigrationTable(db_src,db_dst,'calendar_event_res_partner_rel')

# Calendriers des collègues : en v16, chacun voyait les rendez-vous de tous ; en v20, seulement ses calendriers et ceux
# partagés avec lui => calendrier de chaque utilisateur interne actif partagé avec ses collègues (rôle « writer » :
# modification des rendez-vous non privés, comme en v16), décoché par défaut (aucune personne suivie en v16) ; OdooBot exclu
cr_dst.execute("delete from calendar_user where access_role<>'owner'")
cr_dst.execute("""
    select u.id, u.primary_calendar_id, p.name from res_users u join res_partner p on p.id=u.partner_id
    where u.active and not u.share and u.id<>1 and u.primary_calendar_id is not null order by u.id
""")
utilisateurs = cr_dst.fetchall()
for u in utilisateurs:
    for collegue in utilisateurs:
        if collegue['id']==u['id']:
            continue
        cr_dst.execute("""
            insert into calendar_user (calendar_id,user_id,name,access_role,is_primary,is_filter_active,is_filter_checked,
                filter_color,create_uid,write_uid,create_date,write_date)
            values (%s,%s,%s,'writer',false,true,false,%s,1,1,now(),now())
        """,[collegue['primary_calendar_id'],u['id'],collegue['name'],collegue['id']%11+1])
# Calendrier du rendez-vous : celui de l'organisateur (même calcul que _compute_calendar_id)
cr_dst.execute("update calendar_event e set calendar_id=u.primary_calendar_id from res_users u where u.id=e.user_id")
cnx_dst.commit()
#******************************************************************************


# ** Chatter des essais en v20 ************************************************
# Abonnés, messages et activités des enregistrements créés pendant les essais dans jurabotec20, supprimés par la relance
# (sinon « Erreur, un partenaire ne peut pas suivre deux fois le même objet » sur le transfert qui reprend leur id)
SupprimerChatterOrphelin(db_dst)
#******************************************************************************


# ** Chatter ******************************************************************
# 104 465 messages et 61 836 abonnés des modèles repris avec les ids de la v16 ; nouveaux ids de messages (la v20 a
# déjà les siens) ; suivi des modifications (47 317 valeurs) ajouté au corps (format v20)
# Projets, tâches, mises à jour de projet et rendez-vous ajoutés le 14/11/2026 (140 + 262 messages)
# Non repris : modèles absents ou non repris en v20 (account.account.template, hr.*,
# stock.scrap, is.chat.vllm, account.reconcile.model : 1 seul modèle en v20), discussions (mail.channel), mails sans
# modèle, notifications, chatter orphelin de la v16 (1 011 messages et 966 abonnés d'enregistrements supprimés, dont
# 919 « Variante d'article créé »)
ids_messages = MigrationChatter(db_src,db_dst,[
    'stock.picking',
    'sale.order',
    'account.move',
    'product.product',
    'stock.lot',
    'purchase.order',
    'product.template',
    'account.payment',
    'res.partner',
    'mrp.production',
    'account.account',
    'mrp.bom',
    'is.search.general',
    'crm.team',
    'crm.team.member',
    'res.partner.bank',
    'res.company',
    'account.journal',
    'project.project',
    'project.task',
    'project.update',
    'calendar.event',
])

# Type « snailmail » (courrier, 1 message sur une facture) : module snailmail non installé en v20 => notification
cr_dst.execute("update mail_message set message_type='notification' where message_type='snailmail'")
cnx_dst.commit()

# Pièces jointes des messages (2 819 ; 10 non reprises : événements, discussions, messages d'enregistrements supprimés)
cr_src.execute("select message_id,attachment_id from message_attachment_rel")
execute_values(cr_dst,"insert into message_attachment_rel (message_id,attachment_id) values %s on conflict do nothing",
    [(ids_messages[row['message_id']],ids_pj[row['attachment_id']]) for row in cr_src.fetchall()
     if row['message_id'] in ids_messages and row['attachment_id'] in ids_pj])
cnx_dst.commit()

# Activités des commandes, des transferts et des projets (92) : exceptions (80), ventes incitatives (10), projets (2)
# (sale.mail_act_sale_upsell, supprimé en v20 : Odoo 20 crée une activité « À faire » => mail.mail_activity_data_todo)
MigrationActivites(db_src,db_dst,['sale.order','stock.picking','project.project'],types={'sale.mail_act_sale_upsell':'mail.mail_activity_data_todo'})
#******************************************************************************


# ** Thème de l'entreprise (is_theme_entreprise) ******************************
# Couleurs choisies dans jurabotec20 le 10/10/2026 (pas de thème en v16)
SQL="""
    update res_company set is_theme_couleur='#007859', is_theme_eclaircissement=80;
"""
cr_dst.execute(SQL)
cnx_dst.commit()
#******************************************************************************


# ** Champs v20 à valeur par défaut *******************************************
# Déductibilité des lignes de pièces (100 %, sinon duplication d'une facture refusée) et bouton « Retour » des transferts
ValeursParDefautV20(db_dst)
#******************************************************************************
