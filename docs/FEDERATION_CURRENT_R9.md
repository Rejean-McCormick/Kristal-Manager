# Fédération courante — Manager R9 (candidat local)

Décision du 21 décembre 2026 : Kristal Manager coordonne la fédération. Aucun deuxième dépôt agrégateur ni copie canonique. Les 45 dépôts sont les autorités de leurs 127 Kristals; le Manager maintient l'index de routage et les références de versions. Le registre courant est une **métadonnée privée scellée**, stockée hors Git. Ne pas committer les chemins, identités ou commits d'hôtes privés dans le Manager public.

## Contrat et opérations

`koa.manager.current-federation/1` : owner, commit et index_digest par hôte, tree/state_ref/surface_digest par membre, digest canonique du registre, parent_registry_digest et visibilité/qualification explicites. Chaque capture vérifie la branche et origin via le propriétaire du contrat existant, lit les objets Git commis (pas le contenu du checkout) et vérifie les HEAD à nouveau avant de sceller. La vérification locale n'est pas une vérification de la tête distante. `--verify-remote` est une option explicite (lecture via gh, privé, exact HEAD). Pas de modification des 45 dépôts.

Le profil actuel est 45 hôtes / 127 membres. Ajout, retrait ou changement d'identité/routage exige un contrat et une décision de gestion distincts. Une surface ou un commit avancé peut être capturé dans une nouvelle génération explicite; une vérification d'une génération donnée refuse tout drift. Aucune activation ni qualification sémantique.

Windows (checkout du Manager) : `C:\mycode\Kristal\Kristal-GitHub` à côté de `Kristal-Manager`. Override explicite `--clones` ou `KRISTAL_FEDERATION_CLONES`. L'ancien plan Bootstrap et son digest ont été actualisés lors du déplacement; les anciennes preuves ne sont pas repinnées.

```powershell
$env:PYTHONPATH = 'C:\mycode\Kristal\Kristal-Manager'
py -3 -B -m kristal_manager.current_federation capture --clones 'C:\mycode\Kristal\Kristal-GitHub' --seed 'CHEMIN_REGISTRE_HISTORIQUE' --out 'NOUVEAU_REGISTRE.json'
py -3 -B -m kristal_manager.current_federation verify --clones 'C:\mycode\Kristal\Kristal-GitHub' --registry 'REGISTRE_COURANT.json'
py -3 -B -m kristal_manager.current_federation route --registry 'REGISTRE_COURANT.json' accounting governance
```

Après la première capture, employer `--previous REGISTRE_COURANT.json` à la place de `--seed`; aucune lecture de l'ancre historique n'est nécessaire pour ce parcours. Le registre v1 et les commandes historiques de bootstrap/synchronisation ne sont pas convertis par ce pack : sauvegardés, utilisables dans leur périmètre et non assimilés au nouveau registre.

## Retrait de kristal-public

Ne pas supprimer ce dépôt à ce stade. Les anciens liens, rapports, commandes v1, workflows publics et références de qualification peuvent encore en dépendre. R9 crée une voie courante locale indépendante de l'accès à ce dépôt; il ne migre pas tous les consommateurs. Avant suppression : inventaire des dépendances et référence GitHub, sauvegarde indépendante (branches/tags et LFS si présent), migration des workflows/URLs publiques, autorisation et validation. Aucun changement GitHub dans R9.

## Frontières

Le Manager coordonne les versions; le Framework et l'Authoring Kit définissent les contrats; les lecteurs natifs et générations opérationnelles propriétaires restent responsables de leurs preuves. diK/Skope fournissent observations et résolutions autorisées; Integration Pack assemble l'accès; SemantiK/Spek réalisent des présentations structurées. Ni le registre, ni une observation indexée, ni la réussite d'un build ne rendent un graphe ou un terme qualifié.
