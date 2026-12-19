# Comparaison des quatre niveaux

La commande `python eval.py` recalcule le tableau à partir de [tests.jsonl](../tests.jsonl), des [réponses brutes](published/raw.jsonl) et des [traces](published/traces.jsonl). Elle ne contacte aucun service. Les trois clés de jointure sont `id`, `level` et `attempt`. Les nombres entre parenthèses sont les effectifs. NA indique une mesure absente ou sans objet.

## Résultats du 19 décembre 2026

| Niveau | Recall@5 | MRR@5 | Exactitude par motifs | Réponse correcte avec preuve citée | Abstention | Tâches | pass^3 | Tokens moyens | Secondes |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 0 | — | — | 11/20 | — | 4/5 | — | — | 425 | 4,77 |
| 1 | 19/20 | 0,925 | 19/20 | 18/20 | 5/5 | — | — | 1 484 | 5,35 |
| 2 | 19/20 | 0,925 | 20/20 | 19/20 | 5/5 | 30/30 | 10/10 | 4 876 | 8,42 |
| 3 | 19/20 | 0,892 | 20/20 | 19/20 | 5/5 | 29/30 | 9/10 | 5 016 | 11,10 |

Les 200 requêtes ont une trace et un compte de tokens. Le reclassement ne gagne aucun point de rappel à cinq passages ni d'exactitude sur cet échantillon. Le rappel au premier rang passe de 18/20 à 17/20 et la durée moyenne augmente de 2,69 s. Le niveau 2 est donc préférable pour cette démo. Le niveau 3 reste sélectionné par défaut dans l'interface pour préserver le parcours existant.

AG-06 au niveau 3, essai 3, a échoué après deux plans invalides. Aucun contrôle SQL n'a été exécuté. C'est un échec de tâche malgré l'absence d'erreur de transport. Le plan est demandé avant que le modèle ne voie les passages. Ce seul échec ne démontre donc pas que le reclassement en est la cause.

## Conditions

Le modèle de génération est Claude Sonnet 5.5 via Snowflake Cortex avec température 0 et plafond de 512 tokens par appel. Les essais sont sans historique, sur le jeu de démonstration Atelier Nord, à la date de référence du 31 octobre 2026 à 23 h 59 min 59 s UTC. Les quatre niveaux utilisent le même texte de question. Les réponses peuvent varier d'une exécution à l'autre.

| Niveau | Information accessible |
| --- | --- |
| 0 | Question seule et consigne générale, sans recherche ni outil |
| 1 | Cinq premiers passages par similarité cosinus pgvector |
| 2 | Même recherche dense, plan JSON validé, inspection, profilage et contrôles à la demande |
| 3 | Même agent, seul changement : reclassement des dix candidats denses par le cross-encoder multilingue mmarco-mMiniLMv2-L12-H384-v1 avant de garder cinq passages |

Le découpage suit les sections du Markdown, répète le titre pour garder la référence et limite les fragments à 350 tokens avec 80 de recouvrement pour les longues règles. Les 72 fragments sont indexés avec Qwen3 Embedding 0.6B via Ollama, utilisable localement en français. Ces paramètres reprennent ceux de l'application et ne sont pas optimisés sur ces cas.

## Corpus et contrôle des résultats

* Les 20 questions documentées du jeu RAG sont conservées avec leur section et leur extrait de référence. Les cinq questions absentes excluent une mesure calculable par SQL et une demande d'identifiant de connexion, remplacées par une fréquentation et un dirigeant non documentés.
* Les dix tâches AG reprennent les scénarios de l'agent. AG-01 à AG-07 demandent explicitement inspection et contrôles. AG-08 ajoute le profilage. Après examen des premières traces AG-03, le barème accepte aussi audit à la place de check pour toutes les tâches de contrôle. Cette correction a été faite après observation des sorties. Le profilage supplémentaire ne remplace jamais un contrôle. Le vérificateur exige les outils attendus, les ensembles de clés en anomalie et leurs effectifs, ainsi que les non-évaluables, dont 8 et 9 pour DQ-P02. Les critères rédactionnels historiques ne constituent pas des tests de style.
* AG-09 et AG-10 séparent la demande du choix d'utilisateur. **Le choix est simulé par le banc de test.** Chaque essai utilise un schéma distinct créé dans une transaction PostgreSQL annulée à la fin. AG-09 exige le bon ensemble de pays, la clé 7 et zéro enregistrement après refus. AG-10 n'autorise que le modèle not_blank sur customers.email, vérifie la clé 3, le passage de zéro à une règle, puis demande à l'agent de contrôler l'identifiant relu. Aucune approbation automatique dans Streamlit. Les données métier sont en lecture seule.
* Quatre demandes ambiguës et une hors sujet testent la clarification ou le refus. AM-05 demande une précision sans contexte antérieur. Les scénarios sont publics, conçus pour cette démo, sans prétention de généralisation.

## Lecture du tableau

* **R@1/3/5 et MRR@5** sur 20 questions. Une section de référence par question. Le rang est celui de la première URL exacte, le rang réciproque vaut zéro si elle est absente des cinq passages.
* **Accuracy** sur 20 réponses selon la conjonction des motifs publiés pour chaque cas, insensibles à la casse. **Citation** exige le code attendu ou le numéro du passage pertinent. **Grounded** exige en plus une réponse correcte et l'extrait annoté retrouvé dans la section attendue, après normalisation. Cet indicateur de fidélité vérifie la preuve de référence. Il ne garantit pas que chaque affirmation supplémentaire soit justifiée.
* **Abstain** et **clarify** sur cinq questions chacun, par marqueurs textuels de refus, de manque d'information ou de clarification dans `scripts/metrics.py`. Les formulations libres et les négations peuvent donner des faux positifs ou négatifs. Aucun juge LLM.
* **Task** sur 30 essais par agent, **pass^3** sur dix tâches, succès uniquement si les trois exécutions réussissent. Les niveaux 0 et 1 reçoivent aussi les tâches une fois, sans accès aux outils. Les réponses seules ne prouvent pas un changement d'état.
* **Tokens** est la somme entrée et sortie déclarée par Cortex pour tous les appels de la requête, y compris plan, nouvelle tentative et contrôle après approbation. Les embeddings, le reclassement local et le prix en monnaie ne sont pas comptabilisés. **Seconds** mesure le temps écoulé de la requête complète, avec connexion et recherche, hors préparation du corpus. Quatre travailleurs concurrents, recherche sérialisée pour le modèle CPU. La contention et le démarrage à froid affectent les temps. Les niveaux 2 et 3 ont davantage de tâches répétées, donc comparer les coûts surtout entre eux.
* Les erreurs de requête restent dans les fichiers. Le type d'exception est conservé sans message serveur. Les tokens inconnus sont exclus de la moyenne, jamais remplacés par zéro. Les traces contiennent les phases, noms des outils et arguments réduits aux actions, nombres de tables, identifiants de règles et paramètres de recherche. Les réponses et passages bruts concernent exclusivement la démo.
