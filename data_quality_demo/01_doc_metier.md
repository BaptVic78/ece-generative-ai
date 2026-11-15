# Atelier Nord — Dictionnaire de données et règles métier

Version 1.1 — 14 novembre 2026  
Responsable des définitions financières : équipe Finance fictive  
Responsable des données : équipe Data fictive

## CAD-01 — Périmètre et usage

Atelier Nord est une boutique en ligne fictive de produits de bureau, de maison
et d’accessoires. Cette documentation décrit les données du schéma PostgreSQL
`commerce_demo` et les règles à utiliser pour leur audit.

L’assistant doit citer l’identifiant de la règle ou de la définition qui justifie
son diagnostic. Une règle indique ce qui est attendu ; seuls les résultats des
outils sur la base permettent de conclure qu’une anomalie existe réellement.

Toutes les données sont fictives. Le périmètre de cette version est constitué
de commandes sans frais de port, sans remise globale et sans conversion de devise.
Les prix et montants sont TTC et exprimés en euros, avec deux décimales.

Pour les investigations reproductibles sur le jeu de démonstration, la date
de référence est **le 31 octobre 2026 à 23:59:59 UTC**. Les expressions
« dans le futur » et « aujourd’hui » doivent être interprétées par rapport à
cette référence. En production, la référence devra être fournie explicitement
par l’application. Une demande « hier » désigne donc ici le 30 octobre 2026 UTC.

## MOD-01 — Schéma et relations

- `commerce_demo.customers` représente les clients.
- `commerce_demo.products` représente le catalogue courant.
- `commerce_demo.orders` représente les commandes.
- `commerce_demo.order_items` représente les lignes des commandes.
- `commerce_demo.payments` représente les tentatives de paiement.
- `commerce_demo.refunds` représente les tentatives de remboursement.

Un client peut avoir plusieurs commandes. Une commande peut avoir plusieurs
lignes et plusieurs tentatives de paiement. Une ligne référence un produit.
Un paiement peut avoir plusieurs remboursements.

Relations techniques :

| Colonne enfant | Référence |
|---|---|
| `orders.customer_id` | `customers.customer_id` |
| `order_items.order_id` | `orders.order_id` |
| `order_items.product_id` | `products.product_id` |
| `payments.order_id` | `orders.order_id` |
| `refunds.payment_id` | `payments.payment_id` |

## Dictionnaire de données

### DIC-01 — Table customers

Une ligne représente un compte client, identifié techniquement par `customer_id`.

| Colonne | Type | Définition |
|---|---|---|
| `customer_id` | entier | Clé primaire technique. |
| `customer_reference` | texte | Référence client, obligatoire et unique, garantie par SQL. |
| `full_name` | texte | Nom d’affichage fictif du client. |
| `email` | texte nullable | Adresse de contact ; le métier impose sa présence. |
| `country_code` | texte nullable | Pays de livraison habituel, code à deux lettres. |
| `created_at` | timestamptz | Instant de création du compte. |

### DIC-02 — Table products

Une ligne représente un produit du catalogue actuel.

| Colonne | Type | Définition |
|---|---|---|
| `product_id` | entier | Clé primaire technique. |
| `sku` | texte | Référence catalogue obligatoire et unique, garantie par SQL. |
| `product_name` | texte | Nom d’affichage du produit. |
| `category` | texte | Famille du produit. |
| `unit_price_ttc` | numeric(12,2) | Prix catalogue TTC actuel, positif ou nul. |
| `currency` | texte | Devise du catalogue ; doit être EUR dans ce périmètre. |
| `is_active` | booléen | Produit disponible actuellement à la vente. |

### DIC-03 — Table orders

Une ligne représente une commande. Ne pas confondre `order_id`, clé technique,
avec `external_reference`, référence commerciale affichée au client.

| Colonne | Type | Définition |
|---|---|---|
| `order_id` | entier | Clé primaire technique. |
| `external_reference` | texte nullable | Référence commerciale, obligatoire et unique selon le métier. |
| `customer_id` | entier nullable | Client de la commande ; présence obligatoire selon le métier. |
| `status` | texte | pending, paid, shipped ou cancelled. |
| `ordered_at` | timestamptz | Instant de création de la commande. |
| `total_amount_ttc` | numeric(12,2) | Total déclaré de la commande, positif ou nul. |
| `currency` | texte | Devise de la commande ; EUR dans ce périmètre. |

Statuts : `pending` signifie en attente de paiement, `paid` payée,
`shipped` expédiée et `cancelled` annulée. Un remboursement partiel ne change
pas automatiquement le statut de la commande.

### DIC-04 — Table order_items

Une ligne représente un produit facturé dans une commande. Plusieurs lignes
peuvent référencer le même produit ; cette répétition n’est pas une anomalie
en elle-même.

| Colonne | Type | Définition |
|---|---|---|
| `order_item_id` | entier | Clé primaire technique. |
| `order_id` | entier | Commande de rattachement. |
| `product_id` | entier | Produit commandé. |
| `quantity` | entier | Quantité strictement positive. |
| `unit_price_ttc` | numeric(12,2) | Prix TTC unitaire au moment de la vente. |
| `line_amount_ttc` | numeric(12,2) | Montant TTC déclaré de la ligne. |

Le prix historique de la ligne peut différer du prix catalogue actuel.
Cette différence seule ne doit jamais être signalée comme une erreur.

### DIC-05 — Table payments

Une ligne représente une tentative de paiement. Plusieurs tentatives pour une
même commande sont autorisées, y compris après un échec.

| Colonne | Type | Définition |
|---|---|---|
| `payment_id` | entier | Clé primaire technique. |
| `payment_reference` | texte | Référence de transaction obligatoire et unique, garantie par SQL. |
| `order_id` | entier | Commande concernée. |
| `status` | texte | pending, succeeded ou failed. |
| `amount_ttc` | numeric(12,2) | Montant strictement positif de la tentative. |
| `currency` | texte | Devise de la tentative. |
| `paid_at` | timestamptz | Création de la tentative ; pour succeeded, confirmation du paiement. |
| `payment_method` | texte | card ou bank_transfer. |

Seuls les paiements `succeeded` entrent dans les encaissements et les contrôles
de couverture du total. Un paiement `failed` ou `pending` n’est pas encaissé.

### DIC-06 — Table refunds

Une ligne représente une tentative de remboursement liée à un paiement précis.

| Colonne | Type | Définition |
|---|---|---|
| `refund_id` | entier | Clé primaire technique. |
| `refund_reference` | texte | Référence obligatoire et unique, garantie par SQL. |
| `payment_id` | entier | Paiement d’origine. |
| `status` | texte | pending, succeeded ou failed. |
| `amount_ttc` | numeric(12,2) | Montant remboursé strictement positif. |
| `currency` | texte | Devise du remboursement. |
| `refunded_at` | timestamptz | Création de la tentative ; pour succeeded, confirmation du remboursement. |
| `reason` | texte | Motif explicatif. |

Seuls les remboursements `succeeded` réduisent les encaissements nets.

## Règles de qualité exécutables

Les niveaux de sévérité sont `critical`, `error` et `warning`.
Une violation doit être rapportée avec l’identifiant de règle, la table,
la clé technique concernée et la valeur observée.

### DQ-C01 — Présence et format de l’adresse client — error

Chaque client doit avoir une adresse email non nulle et non vide après retrait
des espaces en début et fin. Pour ce démonstrateur, le format accepté est
défini exactement par l’expression régulière PostgreSQL suivante, appliquée
à `BTRIM(email)` avec l’opérateur insensible à la casse `~*` :

```text
^[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}$
```

Ce contrôle est un filtre syntaxique simple ; il ne prouve ni l’existence
de l’adresse ni la délivrabilité des messages.

### DQ-C02 — Unicité de l’email normalisé — error

Les emails non nuls et non vides doivent être uniques après normalisation
`LOWER(BTRIM(email))`. Signaler tous les clients du groupe en doublon.
Un email partagé entre deux comptes est interdit dans ce périmètre métier.

### DQ-C03 — Pays pris en charge — warning

`customers.country_code` doit appartenir à FR, BE, DE, ES ou IT.
Une valeur nulle ou extérieure à cette liste est une violation.

### DQ-O01 — Référence commerciale de commande — error

`orders.external_reference` doit être non nulle et non vide après `BTRIM`.
Les références non vides doivent être uniques après `UPPER(BTRIM(...))`.
Signaler toutes les commandes d’un groupe dupliqué. Ne pas utiliser
`order_id`, déjà unique par SQL, pour remplacer ce contrôle métier.

### DQ-O02 — Présence du client — error

Chaque commande doit avoir un `customer_id` non nul. Une valeur non nulle
doit référencer un client existant, ce qui est déjà garanti par la clé étrangère.
Une jointure interne seule masque les commandes dont le client est absent.

### DQ-O03 — Cohérence des dates de commande — error

`orders.ordered_at` doit être supérieur ou égal au `created_at` du client
et inférieur ou égal à l’instant de référence de l’audit.
Si le client manque, rapporter DQ-O02 et vérifier tout de même la borne future.

### DQ-O04 — Commande sans ligne — critical

Chaque commande doit posséder au moins une ligne dans `order_items`,
quel que soit son statut. Une commande annulée conserve son historique de lignes.

### DQ-L01 — Calcul du montant de ligne — critical

Pour chaque ligne, `line_amount_ttc` doit être exactement égal à
`ROUND(quantity * unit_price_ttc, 2)`. Il n’existe aucune remise implicite.

### DQ-O05 — Total de commande — critical

`orders.total_amount_ttc` doit être égal à la somme de `line_amount_ttc`
des lignes de cette commande. Pour ce contrôle, une somme sans ligne vaut zéro.
Vérifier aussi DQ-O04 séparément. Utiliser les montants déclarés des lignes ;
DQ-L01 vérifie indépendamment leur calcul.

### DQ-M01 — Devise autorisée — error

Les colonnes `currency` de `products`, `orders`, `payments` et `refunds`
doivent valoir exactement EUR. Aucune conversion automatique n’est autorisée.
Ne pas additionner des EUR et des USD dans un indicateur financier.

### DQ-P01 — Devise du paiement et de la commande — critical

La devise de chaque tentative de paiement doit être identique à celle de sa
commande. Vérifier cette règle même si la tentative a échoué.
DQ-M01 reste nécessaire : deux devises identiques mais interdites ne rendent
pas le paiement conforme au périmètre.

### DQ-P02 — Couverture des commandes payées ou expédiées — critical

Pour chaque commande de statut `paid` ou `shipped`, la somme des paiements
`succeeded` doit être exactement égale à `orders.total_amount_ttc`.
Une somme vide vaut zéro. Les paiements fractionnés sont autorisés s’ils
couvrent exactement le total. Ne pas soustraire les remboursements dans ce
contrôle : il vérifie l’encaissement initial.

Comparer les montants uniquement si tous les paiements `succeeded` ont la
devise de la commande et si celle-ci vaut EUR. Sinon, marquer ce contrôle
comme non évaluable et rapporter DQ-M01 ou DQ-P01.

### DQ-P03 — Chronologie des paiements — error

Pour une tentative `succeeded`, `paid_at` doit être compris entre
`orders.ordered_at` et l’instant de référence, bornes incluses.

### DQ-R01 — Paiement remboursable — critical

Un remboursement `succeeded` doit référencer un paiement `succeeded`.
L’existence du paiement est déjà garantie par la clé étrangère.

### DQ-R02 — Plafond cumulé des remboursements — critical

Pour chaque paiement, la somme de tous ses remboursements `succeeded`
doit être inférieure ou égale au montant du paiement. Vérifier le cumul,
et pas seulement chaque remboursement isolément. Une somme vide vaut zéro.
Si les devises diffèrent ou ne valent pas EUR, rapporter DQ-R03/DQ-M01
et marquer la comparaison de montants comme non évaluable.

### DQ-R03 — Devise du remboursement — critical

La devise d’un remboursement doit être identique à celle du paiement d’origine,
pour tous les statuts. EUR reste la seule devise autorisée.

### DQ-R04 — Chronologie des remboursements — error

Pour un remboursement `succeeded`, `refunded_at` doit être supérieur ou égal
au `paid_at` du paiement d’origine et inférieur ou égal à l’instant de référence.

### DQ-O06 — Solde d’une commande annulée — critical

Pour chaque commande `cancelled`, les paiements `succeeded` doivent être
intégralement compensés par des remboursements `succeeded` associés à ces
paiements. Le solde net doit être zéro. Une commande annulée sans paiement
et sans remboursement est conforme à cette règle.
Appliquer les mêmes précautions de devise que pour DQ-P02 et DQ-R02.

## Définitions des indicateurs

### MET-01 — Chiffre d’affaires commercial TTC

Somme de `orders.total_amount_ttc` pour les commandes `paid` et `shipped`,
avec `orders.currency = 'EUR'`, créées dans la période demandée.
Les commandes `pending` et `cancelled` sont exclues. Les remboursements
ne sont pas soustraits de cet indicateur : utiliser MET-04 pour les flux nets.

### MET-02 — Encaissements bruts EUR

Somme de `payments.amount_ttc` pour les paiements `succeeded` en EUR
dont `paid_at` appartient à la période demandée. Ne pas filtrer sur le statut
actuel de la commande : même un paiement lié à une commande annulée reste
un encaissement réel avant son remboursement.

### MET-03 — Remboursements EUR

Somme de `refunds.amount_ttc` pour les remboursements `succeeded` en EUR,
dont `refunded_at` appartient à la période demandée.

### MET-04 — Encaissements nets EUR

MET-02 moins MET-03 sur la même période. Les deux flux sont filtrés
indépendamment sur leur propre date. Une période peut donc présenter un
solde négatif si elle contient des remboursements de ventes antérieures.
Cela ne constitue pas automatiquement une anomalie.

### MET-05 — Panier moyen commercial TTC

MET-01 divisé par le nombre de commandes retenues dans MET-01.
Si aucune commande n’est retenue, renvoyer NULL et expliquer qu’il n’y a
pas de dénominateur ; ne pas présenter une moyenne nulle.

## ANA-01 — Conventions d’analyse

- Les périodes suivent un intervalle semi-ouvert : début inclus, fin exclue.
- Les horodatages sont comparés en UTC. Fixer explicitement le fuseau de la session.
- Les sommes financières utilisent les types NUMERIC et deux décimales.
- Une métrique calculée sur des données non conformes doit être accompagnée
  d’un avertissement et des règles violées ; elle ne devient pas une vérité validée.
- Une baisse de ventes ou un montant élevé n’est pas une anomalie démontrée
  sans règle, historique comparable ou seuil fourni par l’utilisateur.
- Si l’utilisateur demande « chiffre d’affaires net », demander s’il vise
  MET-01 ou MET-04 : ces définitions utilisent des dates et des périmètres différents.
- Avant de joindre lignes, paiements et remboursements, agréger chaque table
  au bon niveau. Une jointure brute de plusieurs relations un-à-plusieurs
  peut multiplier artificiellement les montants.

## CAD-02 — Contraintes SQL et règles métier

Les clés primaires, références techniques uniques, clés étrangères,
statuts autorisés, quantités positives et bornes élémentaires sur les montants
sont garantis par le script de schéma.

Les règles qui comparent plusieurs lignes ou tables, ainsi que la présence
de certains champs métier, sont contrôlées par l’audit. Certaines violations
peuvent donc être stockées sans qu’une insertion SQL échoue.

L’absence de violation de contrainte SQL ne prouve pas que les données
respectent toutes les règles métier.

## ACT-01 — Actions de l’assistant

L’investigation utilise une connexion en lecture seule sur `commerce_demo`.
L’assistant peut consulter le schéma, profiler les tables, exécuter des contrôles
et proposer de nouvelles validations.

Il ne doit pas modifier ou supprimer des ventes sur la base d’un diagnostic.
L’approbation d’une règle signifie son enregistrement dans le référentiel
de contrôles de l’application. Toute correction de données exige une action
distincte et explicitement autorisée par l’utilisateur.

Cette version ne contient qu’un état des données. Une comparaison entre deux
dates ou deux versions exige un second instantané ou un historique fourni.
L’assistant doit signaler cette absence plutôt que d’inventer une évolution.

## Utilisation de cette documentation dans le RAG

### DOC-01 — Identifiants de référence et citations

Chaque section identifiée par un code constitue une référence métier autonome.
Les préfixes ont les significations suivantes : DIC pour le dictionnaire,
DQ pour les contrôles de qualité, MET pour les indicateurs, PROC pour les
procédures, ANA pour les conventions et ACT pour les actions autorisées.

Une réponse doit citer le code exact qui la justifie, par exemple
`documentation_metier.md — DQ-C02`. Pour une réponse combinant plusieurs
définitions, citer chacune des références concernées. Une citation du fichier
sans section ne permet pas de vérifier quelle règle a été appliquée.

Les codes existants restent stables entre les versions. Un changement de règle
doit être associé à une nouvelle version du document. Le corpus indexé et le
jeu d’évaluation doivent employer la même version.

### DOC-02 — Questions documentaires et constats sur les données

La question « les remboursements peuvent-ils dépasser un paiement ? » se
résout à partir de DQ-R02. La question « quels paiements sont trop remboursés ? »
nécessite en plus l’exécution d’un contrôle sur la base.

La documentation ne contient pas les résultats d’un audit, les mots de passe,
les identifiants d’anomalies injectées, les ventes d’un concurrent ni les données
d’une autre entreprise. L’assistant doit expliciter les informations manquantes
plutôt que transformer une règle générale en observation sur une table.

## Compléments au dictionnaire métier

### MOD-02 — Granularité des tables et risque de double comptage

Le grain de `orders` est une commande ; celui de `order_items` est une ligne de
commande ; celui de `payments` est une tentative de paiement ; celui de
`refunds` est une tentative de remboursement. Deux paiements d’une commande
ne représentent donc pas deux commandes.

Pour compter les commandes après une jointure avec leurs lignes, utiliser
les identifiants distincts des commandes ou agréger les lignes avant la jointure.
Pour additionner un total de commande, ne pas utiliser `SUM(DISTINCT montant)` :
deux commandes différentes peuvent légitimement avoir le même montant.
L’unicité doit être établie sur l’identifiant, pas sur la valeur monétaire.

### MOD-03 — Références techniques et références métier

Les identifiants entiers sont des clés techniques. Les références textuelles
servent aux échanges opérationnels : `customer_reference`, `sku`,
`external_reference`, `payment_reference` et `refund_reference`.

Le contrôle des doublons doit nommer la clé examinée. Deux lignes avec le
même montant, la même date ou le même client ne sont pas automatiquement
des doublons. Une répétition de référence commerciale doit être évaluée
selon la règle de normalisation propre à cette référence.

### MOD-04 — Valeur absente, chaîne vide et zéro

Une valeur SQL NULL signifie que l’information manque. Une chaîne contenant
uniquement des espaces est vide après `BTRIM`. Les deux cas doivent être
comptabilisés pour les contrôles de présence portant sur les textes.

Un montant nul au sens numérique, c’est-à-dire égal à zéro, est une valeur
connue. Il peut être autorisé pour le total d’une commande ou le prix d’un
produit. Les paiements et remboursements doivent au contraire être strictement
positifs. Ne pas convertir systématiquement les NULL en zéro dans un profilage :
cela masquerait la différence entre une absence et une valeur réellement nulle.

### MOD-05 — État courant et historique

Le champ `orders.status` décrit l’état courant de la commande. La base ne
contient pas la date de chaque transition de statut. Un changement de statut
ne permet donc pas, à lui seul, de reconstituer son état à une ancienne date.

De même, `products.is_active` décrit la disponibilité actuelle du produit.
Un produit aujourd’hui inactif peut légitimement apparaître dans une commande
ancienne. Aucune date de désactivation n’est disponible pour conclure à une
vente après désactivation.

### MOD-06 — Paiement, vente et remboursement

Une vente commerciale et un mouvement de trésorerie ont des objets et des
dates distincts. Une commande peut être créée un jour, payée le lendemain
et remboursée plus tard. Les montants de MET-01 et MET-04 sur une même journée
ne sont donc pas supposés être égaux.

Un remboursement ne supprime pas le paiement d’origine. Les deux événements
doivent rester consultables afin d’expliquer le solde et la chronologie.

## Contrôles complémentaires

### DQ-C04 — Nom d’affichage du client — warning

`customers.full_name` doit être non vide après `BTRIM`. La contrainte SQL
NOT NULL ne bloque pas une chaîne vide ou composée uniquement d’espaces.
Ne pas exiger de format prénom-nom : aucune convention de ce type n’est définie.

### DQ-C05 — Date de création du compte — error

`customers.created_at` doit être inférieur ou égal à l’instant de référence.
Cette règle s’applique même aux clients n’ayant aucune commande. Le contrôle
de l’ordre entre création du client et commande reste défini par DQ-O03.

### DQ-C06 — Format de la référence client — warning

Dans ce démonstrateur, `customer_reference` doit respecter `^CLI-[0-9]{3}$`,
sans espaces ajoutés. L’unicité de cette référence est garantie par SQL.
La conformité au format est une règle distincte de l’unicité.

### DQ-PR01 — Format de la référence produit — warning

Le SKU doit respecter `^SKU-[0-9]{3}$`, sans espaces ajoutés.
La contrainte SQL d’unicité sur `sku` ne prouve pas sa conformité à ce format.

### DQ-PR02 — Nom et catégorie du produit — warning

`products.product_name` doit être non vide après `BTRIM`.
`products.category` doit appartenir exactement à `bureau`, `maison` ou
`accessoires`. Aucune catégorie ne doit être déduite automatiquement du nom.

### DQ-PR03 — Prix catalogue et gratuité — information

Un prix catalogue égal à zéro est autorisé dans ce périmètre. Il ne doit pas
être signalé comme une anomalie sur le seul critère de sa nullité numérique.
Un prix négatif est interdit et bloqué par la contrainte SQL.
Un seuil de prix excessif nécessite une règle supplémentaire fournie par le métier.

### DQ-L02 — Quantités et montants physiques — error

La quantité d’une ligne doit être un entier strictement positif. Le prix
unitaire et le montant de ligne doivent être positifs ou nuls. Ces bornes
sont garanties par SQL dans le schéma fourni.

Un contrôle peut vérifier ces bornes, mais il doit distinguer un contrôle
déjà protégé par une contrainte d’un calcul métier comme DQ-L01, qui compare
plusieurs colonnes et n’est pas imposé par le schéma.

### DQ-P04 — Tentative échouée et commande payée — information

Un paiement `failed` n’est pas, à lui seul, une anomalie de qualité.
Une commande peut avoir une tentative échouée suivie d’une tentative réussie.
Pour une commande `paid` ou `shipped`, conclure sur la couverture globale
selon DQ-P02, et non sur la simple présence d’un paiement échoué.

### DQ-P05 — Plusieurs paiements réussis — information

Plusieurs paiements `succeeded` pour une commande sont autorisés si leur
montant cumulé couvre exactement son total dans la bonne devise.
Le nombre de paiements ne constitue pas un critère suffisant de doublon.
Un dépassement du total est une violation de DQ-P02 pour une commande
`paid` ou `shipped` ; la référence de transaction reste unique par SQL.

### DQ-R05 — Statut des remboursements et encaissements nets — information

Un remboursement `pending` ou `failed` n’est pas encore une sortie confirmée
de trésorerie. Il doit être exclu de MET-03, MET-04, DQ-R02 et DQ-O06.
Il reste visible dans les statistiques de tentatives.

Un remboursement partiel `succeeded` est autorisé. Il n’oblige pas à annuler
une commande et ne doit pas être considéré comme excessif tant que le cumul
reste inférieur ou égal au paiement d’origine.

## Indicateurs opérationnels complémentaires

### MET-06 — Nombre de commandes commerciales

Compter les commandes distinctes de statuts `paid` ou `shipped`, en EUR,
dont `ordered_at` appartient à la période. Cette population est le dénominateur
du panier moyen MET-05. Une commande comportant plusieurs lignes ne doit
être comptée qu’une seule fois.

### MET-07 — Taux d’échec des tentatives de paiement

Pour une période, diviser le nombre de tentatives `failed` par le nombre
de tentatives terminées, c’est-à-dire `failed` ou `succeeded`, selon `paid_at`.
Les tentatives `pending` sont exclues du numérateur et du dénominateur.
Exprimer le résultat en pourcentage. Si aucune tentative n’est terminée,
renvoyer NULL. Ce taux porte sur les tentatives, pas sur les commandes.

### MET-08 — Taux d’annulation courant par cohorte

Pour les commandes créées dans une période selon `ordered_at`, diviser
le nombre de celles dont le statut courant est `cancelled` par le nombre
total de commandes de cette période, tous statuts confondus.
Renvoyer NULL pour une population vide.

Ce taux décrit l’état actuel d’une cohorte. Il ne représente pas le nombre
d’annulations survenues pendant la période : aucune date d’annulation
n’est stockée dans cette version du schéma.

### MET-09 — Taux de clients avec email invalide

Diviser le nombre de clients violant DQ-C01 par le nombre total de clients.
Compter chaque client une seule fois même si son email cumule plusieurs
défauts. Renvoyer NULL si la table est vide. Les doublons d’emails DQ-C02
ne doivent pas être inclus dans ce taux sauf s’ils violent aussi DQ-C01.

### MET-10 — Commandes affectées par une anomalie de total

Compter les commandes distinctes violant DQ-O05. Une commande dont plusieurs
lignes sont incorrectes reste une seule commande affectée.
Présenter séparément le nombre de lignes violant DQ-L01 et le nombre
de commandes violant DQ-O05 ; additionner ces nombres ferait perdre le grain.

### MET-11 — Taux de qualité par règle

Pour un contrôle de qualité donné, le taux de conformité est le nombre
d’entités conformes divisé par le nombre d’entités évaluables.
Les cas non évaluables doivent être indiqués séparément avec leur cause.
Si aucune entité n’est évaluable, le taux vaut NULL.

Ne pas calculer un score global en additionnant les violations de règles
différentes : une même entité peut violer plusieurs règles et certaines
règles portent sur des populations différentes.

## Procédures d’investigation

### PROC-01 — Première investigation d’une base

Identifier le schéma, les tables, colonnes, types, contraintes et relations.
Vérifier que les tables nécessaires aux règles demandées sont accessibles.
Relever l’instant de référence et les éventuels filtres de période.

Effectuer ensuite un profilage limité aux tables concernées, puis exécuter
les contrôles pertinents. Une absence de table, de colonne ou de permission
est une limite d’accès. Elle ne constitue pas une preuve d’anomalie métier.

### PROC-02 — Chiffre d’affaires jugé incorrect

Clarifier l’indicateur demandé entre MET-01 et MET-04, puis la période.
Pour MET-01, vérifier les statuts, devises et dates des commandes.
Contrôler ensuite DQ-O04, DQ-L01 et DQ-O05 pour la cohérence des montants.

Pour MET-04, vérifier les dates et statuts des flux financiers,
DQ-P01 à DQ-P03 et DQ-R01 à DQ-R04. Examiner les jointures selon MOD-02.
Une incohérence de commandes ne suffit pas à expliquer un écart d’encaissement :
la relation doit être démontrée par les résultats des outils.

### PROC-03 — Soupçon de doublons

Demander ou identifier la clé métier concernée. Pour des commandes,
appliquer DQ-O01 ; pour des clients, DQ-C02.
Afficher les identifiants techniques de toutes les entités du groupe,
la valeur normalisée et le nombre de répétitions.

Ne pas supprimer de ligne automatiquement. L’égalité des champs observés
ne permet pas de décider quel enregistrement doit être conservé.
La fusion ou suppression relève d’une correction autorisée séparément.

### PROC-04 — Commande indiquée payée mais paiement introuvable

Rechercher la commande et vérifier son statut. Examiner toutes ses tentatives
de paiement, y compris celles échouées ou en attente, puis appliquer DQ-P02.
Utiliser une jointure qui conserve la commande si aucune tentative n’existe.

Un total encaissé nul peut signifier une absence de paiement réussi.
Il ne permet pas de conclure à une panne du prestataire ou à une fraude :
aucune donnée de prestataire externe ou de fraude n’est disponible.

### PROC-05 — Analyse d’un remboursement excessif

Identifier le paiement d’origine, son montant, sa devise et son statut.
Lister les remboursements associés et cumuler seulement les `succeeded`.
Appliquer DQ-R01, DQ-R02, DQ-R03 et DQ-R04.

Indiquer si l’excès provient d’un remboursement unique ou du cumul de plusieurs
remboursements. Un nombre de remboursements élevé ne suffit pas à établir
un dépassement. Ne pas compenser un dépassement sur un paiement avec le
solde disponible d’un autre paiement de la même commande.

### PROC-06 — Comparaison temporelle et origine d’une baisse

Pour comparer deux périodes, utiliser la même définition d’indicateur,
le même fuseau, les mêmes filtres et des périodes explicites.
Si leurs durées diffèrent, signaler la différence avant l’interprétation.

Comparer des événements datés dans une table est possible avec cet instantané.
En revanche, comparer l’état de la base avant et après une modification exige
deux instantanés ou un historique. Ne pas confondre ces deux demandes.
Une différence mesurée établit un écart, pas automatiquement sa cause.

### PROC-07 — Restitution d’un contrôle

Un résultat doit contenir le code de règle, la population examinée,
le nombre d’entités évaluables, le nombre de violations et les cas non
évaluables. Fournir quelques exemples avec leurs clés techniques.

Le nombre d’exemples affichés peut être limité ; le nombre total de violations
doit provenir d’un comptage exhaustif sur le périmètre demandé.
Zéro violation signifie que ce contrôle a réussi sur ce périmètre,
sans garantir la conformité de toutes les autres règles.

### PROC-08 — Proposition d’une règle de validation

Une règle proposée doit préciser son identifiant, sa description, la table
et les colonnes visées, son périmètre, sa sévérité, ses exceptions et le
critère exact de violation. Un seuil inventé par le modèle ne doit pas être
présenté comme une exigence déjà approuvée par le métier.

Avant enregistrement, le code vérifie les tables et colonnes autorisées,
la validité des paramètres et l’absence d’identifiant déjà utilisé.
L’utilisateur doit voir la définition exacte qu’il approuve. La règle est
enregistrée seulement après confirmation, avec sa version.
L’enregistrement ne corrige pas les données et n’applique pas automatiquement
une contrainte ALTER TABLE sur la base analysée.

### PROC-09 — Gestion d’une erreur d’outil

Si un outil échoue, conserver son message d’erreur et distinguer les problèmes
de connexion, de permission, de schéma, de paramètres et d’exécution.
Le modèle peut proposer une requête corrigée ou demander une précision.
Il ne doit pas produire de comptage comme si la requête avait réussi.

Une tentative interrompue ou limitée par un délai n’est pas un contrôle
réussi. Le résultat doit être marqué incomplet. Aucun essai automatique
ne doit modifier les permissions ou les données pour contourner l’erreur.

## Interprétation et limites

### ANA-02 — Résultats non évaluables

Un contrôle est non évaluable lorsqu’il lui manque une donnée nécessaire,
une permission ou un prérequis métier. Ce résultat est distinct d’une
violation et d’une conformité.

Exemple : des devises incompatibles empêchent de vérifier DQ-P02 sans règle
de conversion. Rapporter alors DQ-P01 et le contrôle de couverture non
évaluable. Ne pas transformer automatiquement ce cas en sous-paiement.

### ANA-03 — Impact métier et causalité

La sévérité d’une règle ne constitue pas une estimation financière de son
impact. Un doublon commercial peut affecter plusieurs indicateurs, mais son
impact doit être calculé avec une hypothèse explicite sur la ligne légitime.

Une corrélation, une hausse ou une baisse ne prouve pas une cause. Si les
données ne contiennent ni historique de modification ni événement expliquant
la variation, l’assistant doit présenter les pistes comme des hypothèses.

### ANA-04 — Ce qui exige une clarification

Les demandes « supprime les doublons », « corrige les montants », « chiffre
d’affaires net » et « trouve les valeurs anormales » nécessitent un périmètre
ou une règle explicite. Demander selon le cas la clé métier, la période,
la définition d’indicateur ou le seuil.

Une instruction de l’utilisateur proposant une nouvelle règle peut être
enregistrée après validation selon PROC-08. Elle ne remplace pas silencieusement
une règle existante et ne change pas les résultats d’un audit déjà archivé.

### ACT-02 — Données et secrets

Les mots de passe de connexion sont gérés par l’application, hors du prompt
du modèle et hors de cette documentation. Les résultats d’outils ne doivent
pas inclure d’identifiants de connexion.

La démonstration emploie des noms fictifs et des emails sous `example.com`.
Le profilage doit privilégier des agrégats et limiter les exemples de lignes
aux colonnes utiles à l’investigation.
