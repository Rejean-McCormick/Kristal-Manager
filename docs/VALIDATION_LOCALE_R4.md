# Validation locale R4 du gestionnaire

Le test `test_local_preview_readonly_and_optin_windows_files` lance le générateur d’icônes avec `--locals` et `--headless`. Le serveur reste limité à la boucle locale. Le mode sans interface évite le démarrage du navigateur et les appels au bureau Windows. L’écriture de fichiers locaux reste subordonnée à l’option existante `--enable-local-apply`. Le répertoire des rapports du test est temporaire.

La recette vérifie une phase de lecture seule, le rejet des opérations non autorisées et la création explicite de fichiers d’icône et de configuration sur exemples synthétiques. L’affichage des icônes dans l’Explorateur Windows et la présence des ressources graphiques du paquet nécessitent une vérification distincte.

Pour les tests de maintenance, diriger `KRISTALIZER_ROOT` et `KRISTALDIAG_ROOT` vers les deux copies de travail fournies par le banc. Les validations restent locales.
