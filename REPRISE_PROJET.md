# Reprise du projet — Data Quality Investigator

État relu le 9 décembre 2026, mis à jour le 17 décembre 2026 (contrôles métier et règles validées). Auteurs : Axel Samvelyan et Victor Rouleau.

## 1. Reprendre sur sa machine

Depuis le checkout du dépôt, après avoir sauvegardé son propre travail :

```bash
git status
git pull origin main
uv sync --locked
```

En cas de divergence ou de modifications locales, coordonner l'intégration sans écraser le travail de l'autre. Copier `.env.example` vers `.env` uniquement si ce fichier n'existe pas déjà (`cp .env.example .env` en Git Bash ou `Copy-Item .env.example .env` en PowerShell). Renseigner ses propres accès et ne jamais publier `.env`.

Suivre le [README](README.md) pour installer PostgreSQL/pgvector et créer les deux bases :

| Usage | Base | Configuration |
| --- | --- | --- |
| Documents, chunks et embeddings | `genai_project` | `DB_*` dans `.env` |
| Données métier fictives | `data_quality_demo` | Formulaire de connexion dans Streamlit |

`commerce_demo` est le **schéma** métier, pas le nom de base. Le port 5433 est un exemple de développement à adapter à la machine. Charger `data_quality_demo/01_schema.sql` puis `01_seed.sql` dans une base de démonstration préparée ; le seed attend des tables vides et ne doit pas servir de commande de mise à jour.

```bash
ollama pull qwen3.5:4b
ollama pull qwen3-embedding:0.6b
uv run python -m scripts.index
uv run streamlit run app.py
```

La CLI indexe le fichier suivi `data_quality_demo/01_doc_metier.md`, avec des sources stables `data_quality_demo/01_doc_metier.md#SECTION`. Son ancien chemin vers `01_rag.md`, absent du dépôt, a été corrigé. Attendre le nombre de chunks enregistrés ou déjà indexés ; ne pas supposer un nombre fixe. Les uploads du chat utilisent une source contenant le hash et peuvent donc ne pas correspondre aux annotations exactes de l'évaluation.

Ollama doit rester disponible pour les embeddings même avec un modèle cloud. Le reranker `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1` utilise sentence-transformers sur CPU, pas Ollama. Tokenizer et reranker peuvent télécharger leurs poids au premier lancement. Embeddings : `qwen3-embedding:0.6b` (1024 dimensions), tokenizer `Qwen/Qwen3-Embedding-0.6B`, chunks de 350 tokens avec chevauchement de 80. Recherche : 10 candidats puis 5 passages rerankés.

## 2. Modèles et chaîne commune

| Nom dans le menu | Transport | Réglage du modèle |
| --- | --- | --- |
| Qwen 3.5 4B | Ollama | `LLM_MODEL=qwen3.5:4b` |
| GPT-6 Luna | OpenAI Responses | `OPENAI_MODEL=gpt-6-luna` |
| Claude Sonnet 5.5 | API SQL Snowflake, `AI_COMPLETE` | `SNOWFLAKE_CLAUDE_MODEL=claude-sonnet-5-5` |
| Kimi K3.1 Pro | Cortex REST chat completions | `SNOWFLAKE_KIMI_MODEL=kimi-k3.1-pro` |
| Gemini 4 Hydrogen | API SQL Snowflake, `AI_COMPLETE` | `SNOWFLAKE_GEMINI_MODEL=gemini-4-hydrogen` |

OpenAI utilise uniquement `OPENAI_API_KEY`. Snowflake utilise `SNOWFLAKE_ACCOUNT` et `SNOWFLAKE_PAT` propres à l'utilisateur. Aucun fallback entre fournisseurs. Claude/Gemini exécutent la requête fixe `SELECT AI_COMPLETE(?, ?) AS RESPONSE` sur `/api/v2/statements`, avec arguments liés et polling des requêtes en attente. Un warehouse autorisé est nécessaire : utiliser le défaut du compte ou renseigner `SNOWFLAKE_SQL_WAREHOUSE`. Les variables SQL DATABASE/SCHEMA/ROLE sont optionnelles et doivent désigner ses propres ressources autorisées. Kimi utilise `/api/v2/cortex/v1/chat/completions`.

Le endpoint Messages Claude a renvoyé 403 sur le compte de Victor, d'où le passage à SQL ; cela ne prouve rien pour les autres comptes. Un test réel Claude SQL isolé a ensuite réussi, résultat rapporté séparément. L'accès réel Kimi REST et la génération Gemini restent non validés. Aucun nouvel appel réel n'a été effectué pendant cette revue.

Pour chaque question :

1. `app.py` récupère systématiquement les passages documentaires.
2. Le modèle sélectionné propose un plan `answer`, `inspect`, `profile` ou `audit`.
3. Python valide strictement le plan et résout les noms contre les métadonnées réelles.
4. Python collecte les preuves avec les opérations SQL prédéfinies.
5. Le même modèle synthétise documents et preuves SQL ; Python ajoute les mesures et la trace.

La chaîne ne dépend pas du tool calling natif. Aucun SQL arbitraire émis par un modèle n'est exécuté. Un audit peut inspecter tout `commerce_demo` et profiler seulement `orders`, tout en consultant les passages déjà récupérés. Les enveloppes SQL/JSON sont décodées par l'adaptateur ; un bloc Markdown JSON unique ou une enveloppe `plan` non ambiguë est accepté, sans relâcher la validation des champs. Un plan invalide reçoit au plus une tentative de correction, puis aucune opération PostgreSQL n'est exécutée s'il reste invalide.

Normalement deux appels de génération, trois avec correction ; `max_steps=5` est le plafond par défaut. Inspection limitée à 100 tables et 100 colonnes ; au plus 8 profils par question, 30 secondes par table, 10 secondes par requête et 3 secondes d'attente de verrou. Les troncatures, noms absents/ambigus et erreurs sont signalés. Les profils contiennent des agrégats, jamais les lignes brutes. Les performances et la qualité du plan peuvent différer selon le modèle ; la parité vérifiée concerne la chaîne et les preuves pour des plans équivalents.

## 3. Fichiers et fonctionnalités existantes

| Fichier | Responsabilité |
| --- | --- |
| `app.py` | Chat, choix du modèle, uploads, connexion métier et RAG systématique |
| `agents/agent.py` | Plan commun, validation, collecte, synthèse et preuves affichées |
| `agents/adapters.py` | Authentification séparée, transports et décodage des réponses |
| `backend/tools/inspect_schema.py` | Tables, colonnes, types, nullable ; pas de clés/relations |
| `backend/tools/profile_table.py` | Lignes, NULL et répétitions par colonne |
| `backend/tools/quality_checks.py` | 23 contrôles métier SQL fixes (DQ-…), agrégats et échantillon borné |
| `backend/validation_rules.py` | Propositions de règles, approbation liée à la proposition, référentiel `validation_rules` |
| `backend/business_db.py` | Connexions métier en lecture seule |
| `backend/db.py` | Persistance et recherche vectorielle |
| `backend/rag.py` | Recherche, reranking et génération RAG standalone Ollama |
| `scripts/index.py` | Ingestion Markdown, hash et réutilisation des index |
| `scripts/eval.py` | Évaluation documentaire, hors agent |
| `tests/test_providers.py` | Régressions hors ligne, adaptateurs et Streamlit AppTest |
| `tests/test_quality_checks.py`, `tests/test_validation_rules.py` | Contrôles et règles ; tests PostgreSQL réels si `DQ_TEST_ADMIN_DSN` est défini |
| `tests/test_agent_checks.py` | Actions `check`/`propose_rule`, masquage cloud, boutons d’approbation (AppTest) |

La trace **Outils exécutés** indique les opérations tentées après ouverture de connexion, avec les tables qualifiées pour le profilage. Elle ne prouve pas leur succès. **Mesures vérifiées** affiche les agrégats indépendamment du texte du modèle et **Limites de collecte** indique les échecs partiels. Les passages figurent séparément dans l'expander. Une trace structurée complète (arguments, résultats, durée, coût) reste à développer.

## 4. Vérifications reproductibles

```bash
uv run python -B -m unittest discover -s tests -p test_providers.py -v
uv lock --check --offline
git diff --check
```

Résultat de la revue : **18 tests simulés passent**. AppTest exerce `app.py` pour les cinq modèles : questions de données, documentation, schéma, ambiguïtés, base indisponible et audit combiné schéma/orders/règle documentaire. Les tests comparent les outils et faits chiffrés ; les formats JSON, erreurs sûres, bornes, polling et isolation des credentials sont aussi couverts. Fournisseurs, RAG et bases sont simulés, chargement de `.env` neutralisé et sockets externes bloquées. Ces tests ne mesurent ni qualité réelle ni latence et ne valident pas les accès cloud.

Scénario manuel à exécuter seulement avec ses accès et coûts autorisés : « Inspecte commerce_demo, liste ses tables, identifie dans orders la colonne de référence commerciale, profile le total et les NULL de commerce_demo.orders, consulte la base documentaire sur les codes pays et cite la règle, puis distingue sources SQL et docs. » Attendre une inspection du schéma, le profilage ciblé orders et des sources documentaires, sans confondre une règle citée avec un contrôle SQL exécuté. Les nombres doivent être comparés au seed courant et aux données réellement chargées, pas déduits d'un test simulé.

## 5. Limites et diagnostic

- NULL n'est pas une chaîne vide ; le profilage ne vérifie ni espaces, emails, pays autorisés ni règles intertables. `duplicate_count = COUNT(colonne) - COUNT(DISTINCT colonne)` compte des répétitions supplémentaires non nulles, pas nécessairement des anomalies. Une table vide produit un pourcentage NULL indéfini ; certains types ne supportent pas `COUNT(DISTINCT)`.
- Historique et paramètres métier restent dans la session Streamlit, sans persistance des conversations. Changer de modèle conserve l'historique et l'envoie au nouveau fournisseur avec passages et agrégats, sans mots de passe métier. Une nouvelle session demande une nouvelle configuration.
- Documents/chunks persistent dans PostgreSQL ; plusieurs versions peuvent cohabiter. La recherche n'est pas isolée par session ni par base métier. L'historique n'est pas explicitement tronqué.
- Les valeurs observées des contrôles (dont les emails) sont affichées en clair dans l’interface et envoyées en clair à Qwen local ; pour les modèles cloud, les emails de l’historique et des preuves sont masqués (`c***@domaine`).
- Le RAG s'exécute avant l'agent même pour une question SQL : une panne de la base vectorielle ou d'Ollama peut donc bloquer le parcours. `search_documentation` n'est pas encore implémenté.
- **Incident signalé, non reproduit et non résolu** : schéma visible dans psql mais absent dans la session Streamlit. Vérifier la connexion enregistrée dans cette session et sa base/utilisateur affichés, puis comparer hôte, port, base, droits USAGE/SELECT et noms exacts avec psql. Le README fournit les requêtes de diagnostic. Ne pas conclure à une anomalie métier ni modifier les droits automatiquement.

## 6. Ce qui reste à développer

### Priorité 1 — Ajouter des contrôles métier : `run_quality_checks()` — **fait le 17/12**

Implémenté : 23 règles, action `check` (et `rules` dans `audit`), section « Contrôles métier vérifiés ». Critère de fin vérifié sur PostgreSQL réel : anomalies exactes du seed et zéro violation sur le seed sans anomalies. Voir le README, sections *Business-rule checks* et tests. Texte d’origine conservé ci-dessous.


C’est le prochain outil recommandé. Avec l’inspection et le profilage, cela donnera trois outils métier réellement distincts.

Commencer par des contrôles SQL prédéfinis et identifiés : email obligatoire, unicité des emails normalisés, pays autorisés, cohérence d’un montant de commande avec ses lignes. S’appuyer sur les règles exactes du Markdown.

Retour proposé : identifiant de règle, table, nombre de lignes contrôlées, nombre d’échecs, quelques identifiants concernés et statut. Ne pas envoyer toutes les lignes au modèle. La requête SQL détermine les résultats ; Qwen les explique.

Critère de fin : chaque contrôle retrouve les anomalies attendues du jeu fictif, avec un résultat vérifié automatiquement, y compris sur un jeu sans anomalie.

### Priorité 2 — Rendre le parcours agent observable et testable

- Enregistrer nom de l’outil, arguments, résultat, durée et erreur sans enregistrer les mots de passe.
- Compter les tokens de tous les appels à Qwen d’une investigation ; distinguer ce total du coût des embeddings.
- Tester table inexistante, absence de connexion, arguments invalides, erreur SQL et limite de tours.
- Étendre les 18 tests simulés existants aux nouveaux contrôles, puis prévoir une démonstration réelle complète autorisée.

Critère de fin : une investigation peut être relue et son résultat confirmé par du code, indépendamment de la formulation de la réponse.

### Priorité 3 — Faire du RAG un outil à la demande

Créer un wrapper `search_documentation(question)` réutilisant `retrieve_passages()`. Retirer la recherche systématique de `app.py`, puis intégrer ce choix au plan commun aux cinq modèles. Prévoir un retour explicite si aucun document n’est disponible, et permettre les questions métier qui n’ont besoin que de SQL.

Critère de fin : une demande de schéma fonctionne sans document ; une question sur une règle récupère les passages ; une investigation peut combiner les deux.

### Priorité 4 — Ajouter l’action soumise à validation — **fait le 17/12**

Implémenté : action `propose_rule` (4 modèles structurés), aperçu en lecture seule, boutons Approuver/Refuser, référentiel `genai_project.validation_rules`, règles `USR-…` exécutables par `check`. Critère de fin vérifié : sans approbation, aucune écriture (tests hors ligne et PostgreSQL). Texte d’origine conservé ci-dessous.


Implémenter `save_validation_rules()` avec un aperçu précis dans Streamlit et une approbation explicite avant l’enregistrement. Le modèle ne doit pas pouvoir accorder lui-même l’autorisation.

Conserver la base analysée en lecture seule. Les règles approuvées peuvent être stockées séparément dans l’application. Commencer par des règles structurées et prédéfinies ; éviter l’exécution de SQL arbitraire enregistré par le modèle.

Critère de fin : sans approbation, aucun enregistrement ; après approbation, une règle identifiable est persistée et vérifiable par du code.

### Priorité 5 — Comparer des snapshots

Définir d’abord ce qu’est un snapshot : par exemple les métriques et résultats de contrôles enregistrés à une date, pour une base et une table identifiées. `compare_snapshots()` pourra alors calculer les écarts sans redemander au LLM de les inventer.

Cette extension peut venir après les contrôles et l’action validée. Éviter de développer tous les outils simultanément.

## 7. Évaluation : acquis et travail restant

```bash
uv run python -m scripts.eval
```

Le script lit `tests/rag/test.jsonl` et écrit `tests/rag/resultats-YYYYMMDD-HHMMSS-ffffff.jsonl`. Le README utilise maintenant ce même préfixe.

Le jeu documentaire comporte 20 questions répondables et 5 abstentions. Le script évalue le RAG seul (`answer_question()`), pas la boucle d’agent et ses outils.

Les champs nommés `recall@1`, `recall@3`, `recall@5` indiquent la présence d’une preuve attendue dans les premiers passages, avec égalité de source et recherche d’un extrait normalisé. Avec une seule preuve par question, cette mesure sert d’indicateur de récupération ; elle ne mesure pas le rappel de tous les passages pertinents possibles. Les abstentions sont exclues de ces indicateurs.

`réponse_correcte` et `citation_correcte` restent à annoter ; le script ne calcule pas automatiquement l’exactitude ni la qualité de l’abstention. Les tokens enregistrés sont ceux de l’appel de génération, pas ceux des embeddings ou d’une investigation multi-outils.

Pour le rendu, compléter le jeu conformément à la grille montrée dans les consignes : au moins 40 cas, dont 20 documentaires, 5 abstentions, 10 tâches en plusieurs étapes et 5 demandes ambiguës ou hors sujet. Les 15 derniers cas concernent le comportement de l’agent, pas simplement 15 questions supplémentaires sur le Markdown. Revalider la grille sur les consignes officielles avant le rendu final.

Brouillon proposé le 17/12 : `tests/agent/scenarios.jsonl` contient 10 tâches multiétapes (AG-01 à AG-10) et 5 demandes ambiguës ou hors sujet (AM-01 à AM-05). Les clés attendues proviennent des contrôles vérifiés sur PostgreSQL réel (`EXPECTED_FAILURES` dans `tests/test_quality_checks.py`). Aucun script ne les exécute encore : à relire et brancher ensemble sur l'évaluation de l'agent.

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

- Installer et lancer le projet sur la machine d’Axel ; vérifier les deux opérations SQL actuelles avant de développer.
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
