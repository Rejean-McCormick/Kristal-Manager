# Fédération GitHub privée — mise à jour Manager 2026-12-18 (candidate r1)

> **Extension de continuité proposée (28 décembre 2026)** : [contrôle de continuité privée](PRIVATE_PUBLICATION_CONTINUITY.md). Les plans comparent les surfaces avec les objets Git du commit de base et bloquent tout changement de profil ou retrait de fichiers, même si l’ancien paramètre `--allow-retire-selected` est fourni. Une migration intentionnelle exige une autorité indépendante distincte; le registre et les observations ne sont pas des qualifications.

## Périmètre

23 collections thématiques (105 membres) + 22 dépôts autonomes (22 membres) =
45 destinations privées, 127 Kristals. Le dépôt historique
`Rejean-McCormick/kristal-public` reste indépendant et intact.

Cette mise à jour étend les fonctions opérationnelles de Manager, sans modifier
le canon, les contrats de publication, les versions natives ni les preuves
historiques. Les données du registre sont des observations de routage, et non
des identités sémantiques nouvelles, des autorisations ou des qualifications.
Aucune version/release officielle n'est promue par cet overlay.

L'ancre embarquée `kristal_manager/reference/github_federation_source.json`
vient de l'index et des arbres Git sous `kristals/` de la révision
`e1ff7897d6db591e0bde1a3311ad34a5fd91d4d5` de
`Rejean-McCormick/kristal-public` (lecture GitHub).
La répartition exacte est observée dans les index commités des 45 destinations,
pas supposée à partir de leurs noms. Le registre n'est créé que si les 127
entrées d'origine apparaissent exactement une fois, si leurs arbres Git sont
identiques, si les 45 comptes et les identités autonomes correspondent, et si
les index sont valides. Un dépôt ayant évolué avant ce bootstrap doit être
examiné séparément; on ne recule pas son HEAD.

## Installer puis initialiser sur le poste Windows

Fermer Manager et tout logiciel qui écrit dans ses fichiers. Installer le
patch PS7 depuis une extraction neuve; le manifeste de patch vérifie les
empreintes des fichiers source et destination. Le zip n'est pas un clone Git
ni un remplacement de l'intégralité de Manager. Les anciens manifestes de
livraison et version restent historiques. La procédure sauvegarde les
fichiers remplacés et restitue les fichiers antérieurs en cas d'échec des tests.

Prérequis : Python >=3.11 et Git; GitHub CLI authentifié pour les actions
distantes, accès aux 45 dépôts. Par défaut les clones sont sous
`$HOME/Kristal-GitHub`, le registre local sous
`$env:LOCALAPPDATA/Kristal/github-federation/registry.json`.
Les emplacements sont personnalisables hors de tout checkout Git et hors des
sources canoniques. Ne pas mettre le registre dans un repo.

Depuis la racine Manager :

```powershell
py -3 -m kristal_manager github-federation bootstrap --clone
py -3 -m kristal_manager github-federation status
py -3 -m kristal_manager github-federation status --remote
py -3 -m kristal_manager github-federation route --slug ai --slug zoology
```

Les options globales `--clones` et `--registry` se placent avant le
sous-commande. Sans `--clone`, bootstrap utilise seulement les 45 clones
existants et ne prétend pas que leur visibilité est vérifiée. Avec `--clone`,
il vérifie que chaque destination est privée et que sa branche main distante
correspond au HEAD local. Il n'effectue aucune mise à jour des clones
préexistants, ni écriture GitHub. En cas d'arrêt, relancer la même commande
après avoir résolu la cause : les clones déjà présents sont contrôlés et
réutilisés. En cas de refus/limitation GitHub, aucun autre accès distant ne
suit; attendre la durée requise puis relancer. Ne pas supprimer les clones
pour contourner un contrôle. Un registre créé n'est jamais réécrit par
bootstrap.

## Utilisation dans Manager

- Interface principale : bouton **GitHub Federation…**, ou menu Actions.
- Centre unifié : bouton **GitHub**.
- L'ancien parcours de publication reste accessible depuis le menu Actions.
- **Initialiser / cloner** : import complet (première utilisation).
- **Actualiser localement** : état de chaque dépôt, divergences de membres
  par rapport à la migration, modifications, présence de fichiers Bootstrap.
  Ce dernier indicateur ne valide pas leurs contrats.
- **Vérifier GitHub** : vérifie la visibilité et le HEAD main distants, en
  lecture seule, séparément des observations locales.
- Sélectionner un ou plusieurs dépôts puis **Préparer les candidats**, en
  précisant éventuellement une partie des slugs. Manager répartit les
  surfaces de lecture produites par le Kit dans des dossiers privés séparés.

### Copie dans un clone

```powershell
py -3 -m kristal_manager github-federation sync-local --repository kristal-ai --candidate "D:\Candidates\kristal-ai" --slug ai
```

La prévisualisation retourne un jeton et les fichiers à copier ou retirer.
Le bouton Appliquer ou le même appel CLI avec `--apply --plan-token JETON`
exige le jeton exact. Avec l'extension de continuité, tout retrait et tout changement de profil sont bloqués; l'ancien paramètre `--allow-retire-selected` n'autorise plus une migration. Le moteur historique de copie vérifie la
cohérence des fichiers de surface et de l'index, préserve les membres non
sélectionnés et produit une sauvegarde avec reçu de restauration. La pose
vérifie aussi que le dépôt est encore privé et que le HEAD local correspond à
main distant avant toute écriture locale. Aucune commande git add, commit,
push, reset, clean, création de repo ou changement de visibilité n'est lancée
dans un dépôt opérateur. Pour annuler une pose non commitée, utiliser
`private-collection-rollback --receipt ...`, selon les contrôles existants.

**Blocage attendu pour les 45 dépôts non provisionnés par Bootstrap :**
la migration a copié les surfaces de lecture mais pas les identités hôtes.
La copie dans un clone exige toujours les trois manifestes propriétaires
`.kristal/node.json`, `.kristal/bindings/github.json` et
`.kristal/capabilities.json`, avec liaison à la véritable destination.
Le Bootstrap et les autorités du Framework doivent les établir/valider;
Manager ne fabrique pas de node_id, de preuve C1/C2, ni de capacités.
La préparation des candidats et le registre fonctionnent avant cette étape.

Les parcours historiques de C1/C2, le catalogue sémantique local et les
qualifications indépendantes ne sont pas redirigés ou déclarés conformes.
Il reste à faire adopter les contrats pour les 45 hôtes, qualifier puis
autoriser d'éventuelles publications distantes séparément.

Interface de cette extension en français, comme le centre unifié actuel;
pas de déclaration de conformité au profil multilingue cible.

## Tests

`python -m unittest discover -s tests -p test_github_federation.py -v`

Les 11 tests opèrent sur 45 dépôts Git temporaires synthétiques. Ils couvrent
l'ancre, les comptes, le routage, les erreurs d'origine, les états modifiés,
l'arrêt sur refus simulé, les registres non remplaçables, le verrou Bootstrap,
la copie locale limitée et sa restauration avec préservation du membre voisin.
Les tests ne contactent pas GitHub et ne touchent pas les dépôts de l'utilisateur.
Le snapshot est en cours de mise à jour candidate; la validation Windows,
l'interface graphique interactive, les 45 dépôts privés réels et la
qualification du produit complet restent à réaliser sur le poste.


## Actualisation de l'état observé et maintenance documentaire (18 décembre 2026)

Le journal Windows de l'opérateur confirme `REGISTRY_CREATED`, 45 dépôts, 127 Kristals, `remote_verified_at_bootstrap=true` et 11/11 tests. Le SMARTDUMP du même jour contient le code de la fédération. Ce succès est borné à cette initialisation, pas à une publication ou qualification.

Le premier installateur Bootstrap a réussi ses dix tests fédérés mais a restauré ses fichiers après un échec de test historique lié au séparateur de chemin Windows. Le correctif portable est préparé; la pose des identités hôtes n'est pas encore attestée. Ne pas modifier les README des clones avant le premier commit Bootstrap exact : cela rendrait le plan d'adoption périmé.

Voir [FEDERATED_DOCUMENTATION.md](FEDERATED_DOCUMENTATION.md) pour la génération privée des cinq documents par hôte et le candidat hub.
