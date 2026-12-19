# Comparaison des quatre niveaux

La commande `python eval.py` recalcule le tableau à partir de [tests.jsonl](../tests.jsonl), des [réponses Claude](published/raw.jsonl), des [traces Claude](published/traces.jsonl), des [réponses Qwen](qwen/raw.jsonl) et des [traces Qwen](qwen/traces.jsonl). Elle ne contacte aucun service. Les trois clés de jointure sont `id`, `level` et `attempt`. Les nombres entre parenthèses sont les effectifs. NA indique une mesure absente ou sans objet.

## Résultats du 19 décembre 2026

| Niveau | Modèle | Recall@5 | MRR@5 | Exactitude par motifs | Réponse correcte avec preuve citée | Abstention | Tâches | pass^3 | Tokens moyens | Secondes |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 0 | Claude | — | — | 11/20 | — | 4/5 | — | — | 425 | 4,77 |
| 0 | Qwen | — | — | 6/20 | — | 5/5 | — | — | 130 | 9,34 |
| 1 | Claude | 19/20 | 0,925 | 19/20 | 18/20 | 5/5 | — | — | 1 484 | 5,35 |
| 1 | Qwen | 19/20 | 0,925 | 18/20 | 15/20 | 5/5 | — | — | 788 | 26,86 |
| 2 | Claude | 19/20 | 0,925 | 20/20 | 19/20 | 5/5 | 30/30 | 10/10 | 4 876 | 8,42 |
| 2 | Qwen | 19/20 | 0,925 | 15/20 | 15/20 | 5/5 | 24/30 | 8/10 | 3 288 | 63,79 |
| 3 | Claude | 19/20 | 0,892 | 20/20 | 19/20 | 5/5 | 29/30 | 9/10 | 5 016 | 11,10 |
| 3 | Qwen | 19/20 | 0,892 | 15/20 | 14/20 | 5/5 | 24/30 | 8/10 | 3 373 | 48,74 |

Chaque modèle totalise 200 essais uniques, 200 traces et 200 mesures de tokens. Aucune erreur de transport n’apparaît dans ces traces. Les 151 premiers essais Qwen ont été conservés après interruption du poste. Seuls les 49 essais manquants ont été relancés. Les passages récupérés et leur ordre sont identiques entre les deux modèles pour chaque essai correspondant.

**Claude.** Le reclassement ne gagne aucun point de rappel à cinq passages ni d'exactitude sur cet échantillon. Le rappel au premier rang passe de 18/20 à 17/20 et la durée moyenne augmente de 2,69 s. Le niveau 2 est donc préférable pour cette démo. Le niveau 3 reste sélectionné par défaut dans l'interface pour préserver le parcours existant.

AG-06 au niveau 3, essai 3, a échoué après deux plans invalides. Aucun contrôle SQL n'a été exécuté. C'est un échec de tâche malgré l'absence d'erreur de transport. Le plan est demandé avant que le modèle ne voie les passages. Ce seul échec ne démontre donc pas que le reclassement en est la cause.

**Qwen.** Aux niveaux 2 et 3, les trois répétitions de chacune des tâches AG-08 et AG-10 échouent. Le modèle demande un audit sans règle. Il profile les commandes sans vérifier les références et dates sur AG-08. Sur AG-10, il profile les clients sans proposer de règle, donc aucune approbation ni insertion ne peut intervenir. Les essais de refus AG-09 laissent bien le registre vide. Pour les questions documentaires, le RAG seul obtient le meilleur score Qwen par motifs (18/20).

## Conditions

Claude Sonnet 5.5 est exécuté via Snowflake Cortex avec quatre travailleurs. Qwen 3.5 4B (Ollama d8b0f5e9760c) tourne localement sur CPU Intel Core Ultra 5 125H, un seul travailleur, contexte de 8 192 tokens, réflexion désactivée. Les deux campagnes utilisent une température de 0 et un plafond de 512 tokens générés par appel. Le délai de transport Ollama est de 180 secondes par appel. La latence compare deux configurations complètes. Matériel, concurrence, réseau, caches et redémarrage diffèrent et empêchent d’isoler l’effet du modèle. Les compteurs de tokens dépendent aussi du vocabulaire propre à chaque fournisseur. Les valeurs sensibles des preuves sont masquées pour le cloud et conservées localement dans la démo. Les essais sont sans historique, sur le jeu de démonstration Atelier Nord, à la date de référence du 31 octobre 2026 à 23 h 59 min 59 s UTC. Les quatre niveaux utilisent le même texte de question. Les réponses peuvent varier d'une exécution à l'autre.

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
* **Tokens** est la somme entrée et sortie déclarée par Cortex ou Ollama pour tous les appels de la requête, y compris plan, nouvelle tentative et contrôle après approbation. Les embeddings, le reclassement local et le prix en monnaie ne sont pas comptabilisés. **Seconds** mesure le temps écoulé de la requête complète, avec connexion et recherche, hors préparation du corpus. La recherche est sérialisée sur CPU. La contention et le démarrage à froid affectent les temps. Les niveaux 2 et 3 ont davantage de tâches répétées, donc comparer les coûts surtout entre eux.
* Les erreurs de requête restent dans les fichiers. Le type d'exception est conservé sans message serveur. Les tokens inconnus sont exclus de la moyenne, jamais remplacés par zéro. Les traces contiennent les phases, noms des outils et arguments réduits aux actions, nombres de tables, identifiants de règles et paramètres de recherche. Les réponses et passages bruts concernent exclusivement la démo.
