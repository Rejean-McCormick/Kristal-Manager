# Continuité de la publication privée — extension candidate, 28 décembre 2026

Cette extension s'appuie sur le profil Framework `kristal.github-publication-continuity/1.0`. Aucune adoption normative, aucun changement de profil, aucun renouvellement du registre ni qualification n'est établi par son installation.

## Observation et veto à la copie

Le plan de copie privée (CLI `github-federation sync-local`, `private-collection-sync` et panneaux) inclut l'objet `publication_continuity` au format opérationnel `kristal.github-publication-continuity-batch/1.0`, avec une observation Framework par membre sélectionné. Il contient le dépôt réel, le SHA de base commité, le profil de lecture, l'état, les empreintes et listes de fichiers précédents/candidats. Les modifications, ajouts et retraits sont calculés à partir des octets Git et du candidat effectivement validés; la liste des membres et leurs identités ne sont pas inférées des titres. Le SHA candidat est nul tant qu'il n'existe pas de commit.

Le moteur lit et vérifie les objets de l'index commité et les octets des surfaces sélectionnées (sans checkout). Il réutilise le validateur des collections dans des fichiers temporaires locaux et vérifie que le clone de travail correspond à cette base. Il refuse les liens, les chemins non portables et les surfaces trop volumineuses pour cette vérification (256 Mio par membre). L'empreinte du rapport entre dans le jeton du plan; elle n'est pas une signature. À l'application le rapport est recalculé, et le candidat copié est recontrôlé avant que le clone soit modifié.

Un passage de profil dans les deux directions, un retrait même dans un profil constant, ou une première adoption sans référence engagée sont arrêtés avant copie. L'ancien argument `--allow-retire-selected` est accepté pour compatibilité d'interface mais ne lève plus le verrou. Une migration intentionnelle exige un parcours propriétaire séparé avec décision indépendante spécifique au dépôt, à la base exacte, au candidat et à la liste exacte des retraits. Ce parcours d'autorité n'est ni inventé ni activé par cette extension. Ne pas utiliser l'ancien parcours pour le contourner. Fermer les autres auteurs/écrivains avant une opération. Les sauvegardes de copie et reçus de restauration restent compatibles.

## Reprise d'un commit déjà préparé

```python
from pathlib import Path
from kristal_manager.publication_continuity import inspect_committed_transition, assert_continuity

report = inspect_committed_transition(
    Path(r"C:\mycode\Kristal\Kristal-GitHub\nom-du-depot"),
    base_commit="SHA_DE_BASE_40_HEX",
    candidate_commit="SHA_CANDIDAT_40_HEX",
    slugs=["slug-exact"],
    repository="proprietaire/nom-du-depot",
)
assert_continuity(report)
```

Le clone doit être propre, provisionné selon Bootstrap, et son HEAD correspondre au candidat. Le commit doit être un enfant direct unique de la base. Les index/objets des deux revisions sont lus, les surfaces sélectionnées sont validées, les membres voisins et les chemins hors périmètre exact sont contrôlés. La copie de travail du candidat est aussi vérifiée. Cette inspection locale ne modifie ni les branches, ni les fichiers du clone, ni le distant. Le programme qui envisage une publication doit recalculer cette observation avant tout push, puis vérifier séparément la base et les ACL privées distantes, la référence qualifiée, et l'autorisation externe applicable.

## Limite de qualification indépendante

Le profil GitHub de Framework distingue une surface de lecture dérivée, une publication V10 et une activation V9. Les formats historiques `kristal.c2-public-authorization/0.1-candidate` et `kristal.c2-prepublic-qualification/0.1-candidate` de Manager protègent l'exposition **publique**, avec magasin de confiance, révocations et signatures Ed25519 distinctes. Ils ne sont pas une preuve d'une autorité privée adoptée. Ne pas les rediriger, en générer de nouvelles clés, ou accepter une référence texte libre comme preuve. Le registre de migration et les rapports de KristalDiag/continuité ne sont pas non plus des preuves de cette autorité.

Le parcours privé doit rester bloqué lorsque le dispositif propriétaire de qualification/autorisation de l'exact commit n'est pas vérifiable. Les preuves, contrats d'autorité, ancres de confiance, périmètres, révocations et clés (privées **chez leurs détenteurs**, jamais dans un ZIP de correction) sont à adopter et confirmer séparément. Cette extension produit exclusivement des observations et un veto local; elle n'implémente aucun push.

## Validation locale

`python -m unittest discover -s tests -p test_publication_continuity.py -v` et `python -m unittest discover -s tests -p test_github_federation.py -v`. Les tests sont hors réseau et ne touchent pas les dépôts opérateur.
