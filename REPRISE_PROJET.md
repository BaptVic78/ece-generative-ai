# Reprise du projet — Data Quality Investigator

État du code relu le 18 novembre 2026. Auteurs du projet : Axel Alacache et Victor Rouleau.

Ce document sert de point d’entrée pour reprendre le développement. Les fonctionnalités indiquées comme présentes ont été constatées dans le code ; cette revue n’est pas une nouvelle validation complète sur PostgreSQL et Ollama.


## Mise à jour pour Axel — 18 novembre 2026

- `app.py` propose Ollama / OpenAI et transmet `provider` à `run_agent()`. Les erreurs du SDK OpenAI sont affichées dans le chat.
- OpenAI utilise `client.responses.create()`, des schémas JSON stricts pour les deux outils, puis des résultats `function_call_output` reliés par `call_id`. Tous les éléments de `response.output` sont conservés entre les tours.
- Pour démarrer, lancer `uv sync --locked`, compléter `OPENAI_API_KEY` et `OPENAI_MODEL=gpt-6-luna` dans `.env`, puis choisir OpenAI dans Streamlit. La clé doit avoir accès au modèle et disposer de quota.
- Ollama reste nécessaire aux embeddings. `scripts/eval.py` et la génération RAG seule utilisent toujours Ollama.
- L’historique est commun aux deux fournisseurs. En sélectionnant OpenAI, les messages, passages documentaires et résultats des outils sont transmis à son API.
- `finalize_reply()` ajoute les outils à toutes les sorties normales de l’agent. La liste est réinitialisée à chaque question et dédupliquée. Elle enregistre les exécutions lancées après ouverture de la connexion, y compris une éventuelle erreur SQL ultérieure. Elle ne prouve pas que tous les contrôles ont réussi.
- Pour ajouter un outil, mettre à jour sa déclaration et son exécution dans les deux branches de `agents/agent.py`. Coordonner ce fichier avec Victor.
- Les contrôles de chaînes vides ou d’espaces restent à développer. Le profilage actuel mesure les NULL et les répétitions.

## 1. Objectif actuel

Construire un assistant local dans Streamlit pour investiguer la qualité des données d’une base PostgreSQL. Il combine :

- des outils SQL qui mesurent les données réelles ;
- un RAG sur la documentation métier qui explique comment interpréter ces mesures ;
- Qwen via Ollama ou un modèle OpenAI qui choisit les outils, exploite leurs résultats et formule une réponse.

Exemple : l’outil mesure un email NULL ; la documentation indique si un email est obligatoire ; l’agent rapproche ces informations pour signaler une anomalie justifiée.

Le projet a changé de sujet : l’optimisation de pipelines RAG et le corpus Python appartiennent à l’ancien périmètre. Il ne faut pas les réintroduire. Le RAG est maintenant un composant de l’assistant de qualité des données.

## 2. Ce qui est déjà développé

| Composant | État actuel |
| --- | --- |
| Interface Streamlit | Chat, historique en session, dépôt de plusieurs fichiers Markdown dans le chat, affichage des passages consultés et de la durée. |
| Connexion métier | Formulaire avec hôte, port, base, utilisateur et mot de passe ; test avant sauvegarde en session. |
| Ingestion documentaire | Lecture du Markdown, découpage par sections puis par tokens avec chevauchement, embeddings par lots, persistance PostgreSQL. |
| Détection des documents déjà indexés | SHA-256 du contenu et signature des paramètres d’indexation. Même contenu et même signature : réutilisation sans recalcul des embeddings. |
| Traçabilité | Tables `documents` et `chunks`, clé étrangère `document_id`, référence du fichier et de la section dans les sources. |
| Recherche | Similarité cosinus avec pgvector, 10 candidats, puis reranking pour conserver 5 passages. |
| Agent | Choix Ollama / OpenAI dans Streamlit, SDK Ollama et API OpenAI Responses, boucle d’appels d’outils, validation des arguments, retour JSON des outils et limite de tours. |
| Inspection du schéma | Tables, colonnes, types et caractère nullable. Pas encore de description des clés primaires et étrangères. |
| Profilage | Nombre de lignes, nombre et pourcentage de NULL, occurrences répétées non nulles pour chaque colonne. |
| Évaluation RAG | Questions annotées, passages récupérés, rang de la preuve, indicateurs à 1/3/5, tokens et durée enregistrés en JSONL. |
| Démonstration | Schéma `commerce_demo`, données fictives avec anomalies intentionnelles et documentation métier Markdown. |

Vérifications du 18 novembre : syntaxe Python, cohérence du verrouillage uv et six scénarios simulés de la boucle agent validés. Aucun nouvel appel réel à OpenAI, Ollama ou PostgreSQL pendant cette revue.

### Modèles et paramètres actuels

- Génération : `qwen3.5:4b` via Ollama ou `gpt-6-luna` via OpenAI (`OPENAI_MODEL`).
- Embeddings : `qwen3-embedding:0.6b`, vecteurs de 1024 valeurs.
- Tokenizer : `Qwen/Qwen3-Embedding-0.6B`.
- Reranking CPU : `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1`.
- Découpage : cible de 350 tokens et chevauchement de 80 ; les titres de section sont pris en compte dans le budget.
- Agent : `max_steps=5` pour les deux fournisseurs. Ollama utilise une température de 0, un contexte de 8192 et une limite de 512 tokens par appel. Ces options ne sont pas transmises à OpenAI.

`max_steps` limite les appels au modèle sélectionné, pas le nombre total d’outils : un tour peut demander plusieurs outils.

## 3. Comprendre les fichiers

```text
app.py                          Interface et orchestration du chat
agents/agent.py                 Boucle de l’agent et wrappers des outils
backend/business_db.py          Connexion à la base métier
backend/db.py                   Stockage documentaire et recherche vectorielle
backend/rag.py                  Recherche, reranking et réponse RAG seule
backend/tools/inspect_schema.py Fonction SQL d’inspection
backend/tools/profile_table.py  Fonction SQL de profilage
scripts/index.py                Ingestion du Markdown et embeddings
scripts/eval.py                 Évaluation du RAG seul
postgresql/dbvector_schema.sql  Extension vector, documents, chunks et migration
 data_quality_demo/01_schema.sql Schéma métier de démonstration
 data_quality_demo/01_seed.sql   Jeu de données avec anomalies
 data_quality_demo/01_doc_metier.md Documentation à indexer
tests/rag/test.jsonl             Questions documentaires et abstentions
.env.example                    Variables à renseigner localement
```

Les chemins de cette page sont relatifs à la racine du dépôt.

### Deux bases à ne pas confondre

- `genai_project` : stockage des documents, chunks et embeddings ; connexion dans `.env`.
- `data_quality_demo` : base métier analysée ; connexion saisie dans Streamlit. `commerce_demo` est un schéma dans cette base, pas son nom de base.

Les identifiants métier ne sont pas ajoutés aux messages du LLM ni écrits sur disque par ce parcours. Les paramètres restent en session Streamlit. Les connexions créées par `business_db_connection()` utilisent des transactions en lecture seule. Si une connexion est passée directement à `run_agent()`, son appelant doit aussi garantir les droits appropriés.

### Parcours actuel d’une question

```text
Question dans Streamlit
  → recherche vectorielle + reranking (systématiques actuellement)
  → run_agent(question, passages, historique, paramètres métier)
  → réponse directe OU demande d’un outil par le modèle sélectionné
  → exécution Python/SQL et ajout du résultat JSON aux messages
  → nouvel appel au modèle jusqu’à la réponse ou la limite de tours
```

La recherche documentaire n’est pas encore un outil choisi par l’agent. Le chat dépend donc encore d’Ollama pour les embeddings et de la base vectorielle, même pour une question purement SQL. L’absence de document ne rend pas le profilage conceptuellement impossible, mais le parcours actuel doit encore être testé et adapté pour fonctionner sans cette dépendance.

### Fonctions SQL et wrappers : distinction importante

`inspect_schema(connection)` et `profile_table(connection, schema_name, table_name)` exécutent le travail SQL.

Les wrappers exposés à Qwen sont `inspect_database()` et `profile_database_table(schema_name, table_name)`. Ils ajoutent la connexion côté Python. Qwen fournit seulement les noms du schéma et de la table, jamais les identifiants de connexion.

## 4. Démarrer sur une nouvelle machine

Suivre les commandes détaillées du README pour installer uv, Ollama, PostgreSQL et pgvector, créer les deux bases et charger les deux scripts de démonstration.

Ensuite, depuis la racine du dépôt :

```bash
uv sync --locked
cp .env.example .env
ollama pull qwen3.5:4b
ollama pull qwen3-embedding:0.6b
```

Adapter `.env` pour `genai_project` et les modèles. Ne jamais committer ce fichier. Le port utilisé pour le développement est 5433 ; l’adapter à son installation.

Indexer la documentation de référence puis lancer l’interface :

```bash
uv run scripts/index.py
uv run streamlit run app.py
```

L’indexation CLI garde une référence stable `data_quality_demo/01_doc_metier.md#SECTION`, utilisée par les annotations des tests. Un document déposé dans le chat peut avoir une référence comportant son hash ; pour reproduire les tests, privilégier l’ingestion CLI de la documentation fournie.

Dans Streamlit, configurer la connexion à `data_quality_demo`. Essayer :

1. « Quelles tables contient ma base et quelles sont les colonnes de customers ? »
2. « Analyse les valeurs nulles et répétées de commerce_demo.customers. »
3. Une question sur une règle métier présente dans le Markdown, en vérifiant la référence citée.

Le fichier de seed attend des tables vides ; ne pas le relancer comme une simple commande d’actualisation.

## 5. Limites et pièges déjà identifiés

### Profilage et interprétation

- `duplicate_count = COUNT(colonne) - COUNT(DISTINCT colonne)` compte les occurrences supplémentaires non nulles. Pour `A, A, A, B`, le résultat vaut 2.
- Des pays répétés sont normaux : les répétitions ne deviennent des anomalies que si une règle impose l’unicité.
- Le profilage ne contrôle pas les chaînes vides, les espaces, le format des emails, les pays autorisés, les relations ou les montants entre tables.
- Un email peut paraître distinct avant normalisation, mais être un doublon métier après suppression des espaces et passage en minuscules.
- La table vide donne un pourcentage de NULL indéfini (`None`).
- Une requête est exécutée par colonne : acceptable pour la démonstration, potentiellement coûteux sur de grandes tables.
- `COUNT(DISTINCT ...)` suppose un type permettant cette comparaison ; ne pas présenter l’outil comme universel pour tous les types PostgreSQL sans adaptation.

Un premier essai a donné des mesures cohérentes, mais Qwen avait interprété les pays répétés comme des anomalies. Une consigne a été ajoutée au prompt. Il reste à vérifier ce comportement par des cas de test, pas seulement par une consigne.

### Documents et sessions

- Même nom de fichier ne signifie pas même contenu : la détection utilise les octets et les paramètres d’indexation.
- Une version modifiée peut cohabiter avec l’ancienne. La politique de remplacement des versions reste à définir.
- Les documents sont persistants et la recherche actuelle n’est pas filtrée par session ou base métier. Il n’y a pas encore d’isolation documentaire entre utilisateurs.
- L’historique transmis au modèle n’est pas encore limité explicitement ; surveiller la fenêtre de contexte.

### Observabilité de l’agent

La réponse affiche les noms uniques des outils exécutés pour la question, ou « Aucun pour cette question. ». Une trace structurée complète des appels, arguments, résultats et durées des outils reste à ajouter. La limite d’étapes arrête l’agent même si le dernier résultat aurait nécessité un tour supplémentaire pour être résumé.

## 6. Ce qui reste à développer

### Priorité 1 — Ajouter des contrôles métier : `run_quality_checks()`

C’est le prochain outil recommandé. Avec l’inspection et le profilage, cela donnera trois outils métier réellement distincts.

Commencer par des contrôles SQL prédéfinis et identifiés : email obligatoire, unicité des emails normalisés, pays autorisés, cohérence d’un montant de commande avec ses lignes. S’appuyer sur les règles exactes du Markdown.

Retour proposé : identifiant de règle, table, nombre de lignes contrôlées, nombre d’échecs, quelques identifiants concernés et statut. Ne pas envoyer toutes les lignes au modèle. La requête SQL détermine les résultats ; Qwen les explique.

Critère de fin : chaque contrôle retrouve les anomalies attendues du jeu fictif, avec un résultat vérifié automatiquement, y compris sur un jeu sans anomalie.

### Priorité 2 — Rendre le parcours agent observable et testable

- Enregistrer nom de l’outil, arguments, résultat, durée et erreur sans enregistrer les mots de passe.
- Compter les tokens de tous les appels à Qwen d’une investigation ; distinguer ce total du coût des embeddings.
- Tester table inexistante, absence de connexion, arguments invalides, erreur SQL et limite de tours.
- Ajouter des tests unitaires avec appels Ollama simulés, puis une démonstration réelle complète.

Critère de fin : une investigation peut être relue et son résultat confirmé par du code, indépendamment de la formulation de la réponse.

### Priorité 3 — Faire du RAG un outil à la demande

Créer un wrapper `search_documentation(question)` réutilisant `retrieve_passages()`. Retirer la recherche systématique de `app.py`, puis laisser Qwen choisir les outils. Prévoir un retour explicite si aucun document n’est disponible, et permettre les questions métier qui n’ont besoin que de SQL.

Critère de fin : une demande de schéma fonctionne sans document ; une question sur une règle récupère les passages ; une investigation peut combiner les deux.

### Priorité 4 — Ajouter l’action soumise à validation

Implémenter `save_validation_rules()` avec un aperçu précis dans Streamlit et une approbation explicite avant l’enregistrement. Le modèle ne doit pas pouvoir accorder lui-même l’autorisation.

Conserver la base analysée en lecture seule. Les règles approuvées peuvent être stockées séparément dans l’application. Commencer par des règles structurées et prédéfinies ; éviter l’exécution de SQL arbitraire enregistré par le modèle.

Critère de fin : sans approbation, aucun enregistrement ; après approbation, une règle identifiable est persistée et vérifiable par du code.

### Priorité 5 — Comparer des snapshots

Définir d’abord ce qu’est un snapshot : par exemple les métriques et résultats de contrôles enregistrés à une date, pour une base et une table identifiées. `compare_snapshots()` pourra alors calculer les écarts sans redemander au LLM de les inventer.

Cette extension peut venir après les contrôles et l’action validée. Éviter de développer tous les outils simultanément.

## 7. Évaluation : acquis et travail restant

```bash
uv run scripts/eval.py
```

Le script lit `tests/rag/test.jsonl` et écrit `tests/rag/resultats-YYYYMMDD-HHMMSS-ffffff.jsonl`. Le README utilise maintenant ce même préfixe.

Le jeu documentaire comporte 20 questions répondables et 5 abstentions. Le script évalue le RAG seul (`answer_question()`), pas la boucle d’agent et ses outils.

Les champs nommés `recall@1`, `recall@3`, `recall@5` indiquent la présence d’une preuve attendue dans les premiers passages, avec égalité de source et recherche d’un extrait normalisé. Avec une seule preuve par question, cette mesure sert d’indicateur de récupération ; elle ne mesure pas le rappel de tous les passages pertinents possibles. Les abstentions sont exclues de ces indicateurs.

`réponse_correcte` et `citation_correcte` restent à annoter ; le script ne calcule pas automatiquement l’exactitude ni la qualité de l’abstention. Les tokens enregistrés sont ceux de l’appel de génération, pas ceux des embeddings ou d’une investigation multi-outils.

Pour le rendu, compléter le jeu conformément à la grille montrée dans les consignes : au moins 40 cas, dont 20 documentaires, 5 abstentions, 10 tâches en plusieurs étapes et 5 demandes ambiguës ou hors sujet. Les 15 derniers cas concernent le comportement de l’agent, pas simplement 15 questions supplémentaires sur le Markdown. Revalider la grille sur les consignes officielles avant le rendu final.

Pour chaque tâche agentique, définir un état final vérifiable : contrôles exécutés et résultats attendus, règle enregistrée après approbation, absence d’écriture après refus, etc. Comparer les niveaux LLM seul / RAG / agent sur les cas appropriés, en séparant qualité documentaire, succès des tâches, coût et latence. Ne pas sélectionner uniquement les cas réussis et conserver des cas non utilisés pour ajuster le prompt.

## 8. Répartition proposée et plan de travail

Cette répartition est une proposition à valider ensemble. Elle attribue les prochaines tâches sans estimer une fraction d’avancement ni garantir une charge identique : ajuster les responsabilités selon les difficultés rencontrées.

### Axel — Contrôles métier et action avec approbation

- Développer `run_quality_checks()` et ses contrôles SQL prédéfinis, à partir des règles du Markdown.
- Ajouter le wrapper et son exécution dans l’agent, en coordination avec Victor.
- Écrire les tests qui vérifient les anomalies attendues et les cas sans anomalie.
- Développer l’enregistrement de règles structurées avec aperçu et approbation explicite dans Streamlit.
- Vérifier qu’un refus ou une absence d’approbation ne provoque aucun enregistrement.

Livrable : l’agent identifie des violations métier vérifiables et peut enregistrer une règle uniquement après approbation.

### Victor — Traces, recherche documentaire et évaluation

- Ajouter les traces des appels d’outils : nom, arguments, résultats, erreurs et durées, sans identifiants de connexion.
- Mesurer les tokens et la latence de l’investigation complète, sur tous les appels au modèle.
- Transformer la recherche documentaire en outil à la demande et adapter le chat pour ne plus la lancer systématiquement.
- Vérifier les parcours sans document, sans connexion métier et avec une limite de tours atteinte.
- Consolider l’évaluation RAG existante et préparer l’évaluation de l’agent avec Axel.

Livrable : les investigations sont observables, la documentation est consultée selon le besoin et les résultats peuvent être évalués de façon reproductible.

### Travail commun

- Installer et lancer le projet sur la machine d’Axel ; vérifier les deux outils actuels avant de développer.
- Définir les 10 scénarios multiétapes et les 5 demandes ambiguës ou hors sujet, avec des critères de réussite vérifiables par du code lorsque nécessaire.
- Intégrer les fonctionnalités progressivement et tester chaque parcours de bout en bout.
- Effectuer l’évaluation finale, analyser les erreurs et mettre à jour le README.
- Préparer ensemble le rapport et la démonstration ; chacun doit pouvoir expliquer le fonctionnement global.

### Ordre recommandé

1. Valider l’installation sur les deux machines et convenir des formats de résultats des outils et des traces.
2. Développer en parallèle les contrôles métier (Axel) et les traces d’exécution (Victor).
3. Intégrer le troisième outil et vérifier une investigation complète.
4. Développer en parallèle l’action avec approbation (Axel) et la recherche documentaire à la demande (Victor).
5. Réunir les tests, corriger les erreurs puis préparer l’évaluation et le rendu ensemble.
6. N’ajouter `compare_snapshots()` qu’après les fonctionnalités prioritaires, selon le temps disponible ; attribuer cette extension ensemble.

Pour éviter les conflits, coordonner les modifications de `agents/agent.py` et `app.py`, qui seront les deux fichiers partagés les plus sensibles. Préférer de petites modifications compréhensibles et une validation de bout en bout après chaque nouvel outil.
