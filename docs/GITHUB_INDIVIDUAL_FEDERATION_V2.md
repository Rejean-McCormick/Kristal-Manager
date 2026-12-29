# Fédération GitHub individuelle — Manager v2

## Périmètre opérationnel

- Le registre historique `koa.manager.github-federation-registry/1.0` reste lisible. La version v2 accepte uniquement les mêmes 127 identités `state_ref`, une par dépôt `kristal-<slug>`. Le nom du dépôt est la route physique; les éventuelles catégories sont des métadonnées.
- Les 105 nouveaux dépôts sont **privés à la création**. Les 22 dépôts autonomes sont réutilisés sans changement de visibilité; la migration ne rend rien public.
- Les anciennes collections, l'ancien registre, les clones, les sources canoniques et leurs journaux restent présents. Elles ne sont ni supprimées ni réutilisées comme nouvelles routes après l'activation.
- Le registre n'est ni une preuve de qualification, ni une permission. Le statut de visibilité observé auprès de GitHub peut diverger ultérieurement.
- La présence de `registry-v2.json` n'active pas V2. Le Manager requiert le pointeur explicite `%LOCALAPPDATA%/Kristal/github-federation/active-registry.json` contenant exactement `format=koa.manager.github-federation-active/1.0`, `registry=<chemin absolu du registry-v2.json voisin>` et `registry_digest=<empreinte exacte du registre V2>`. Le script de migration réalise cette activation séparément après vérification. Un pointeur mal formé ou un digest différent bloque.
- Une fois V2 actif, une ancienne route groupée V1 est en lecture seule. Un journal V1 autonome ne peut être repris que si le même Kristal, le même dépôt et le même `state_ref` demeurent privés et présents dans V2. V2 candidat non actif : lecture seulement. Les anciennes sessions ne sont pas réécrites.

## Manager et Updater

Les API `load_registry`, `route`, `audit`, `stage`, `local_sync` acceptent les deux versions du registre. Le Manager GUI et CLI affichent et utilisent le routage courant sans compter 45 hôtes en dur. `current_federation` conserve le format /1 historique et produit `koa.manager.current-federation/2` pour un ancrage V2. Une capture explicite vérifie la portée entière; si des commits locaux autonomes attendent publication, une vérification distante intégrale peut refuser jusqu'à leur résolution.

Le nouveau `private_owner_gate.py` porte uniquement la politique privée approuvée : confirmation locale explicite liée au digest de la demande, compte GitHub authentifié du propriétaire prévu, permission de pousser, dépôt encore privé, HEAD distant exact = parent direct, SHA local exact, intégrité de surface et du clone, contrôle d'identités et de continuité. Ce n'est pas une signature, une certification C1/C2/C3 ni un reçu de qualification indépendante. Aucun émetteur artificiel. Le transfert Git réel reste à l'Updater après nouvelle vérification.

Les garde-fous de continuité précédents restent : **aucun retrait de fichier, aucune réduction ou extension de profil, aucune modification hors sélection** dans le parcours ordinaire. Tout retrait, changement de profil, nouvelle qualification ou publication publique exige un parcours distinct. Les dépôts enregistrés publics sont **en lecture seule** dans ce Manager/Updater; les anciens composants de contrôle public ne sont pas modifiés.

## Visibilité propre à chaque Kristal

La nouvelle unité GitHub permet un réglage individuel. Ce pack ne fournit volontairement aucun bouton qui expose un dépôt en public. Il ne choisit pas de visibilité à la place du propriétaire.

Un changement GitHub `private → public` expose potentiellement tout le dépôt, y compris son historique. Le retour à privé ne retire pas les copies déjà consultées. Avant une transition, faire examiner l'ensemble de l'historique, les branches et les artefacts, autoriser la diffusion publique par le parcours propriétaire/C1/C2 applicable, préparer une surface publique qualifiée et la liaison hôte V10 correspondante. Un dépôt privé contenant des informations historiques sensibles peut nécessiter une nouvelle projection publique propre plutôt qu'une réouverture de son historique.

Après une transition **déjà réalisée et autorisée** par ce parcours séparé, le module suivant observe seulement la visibilité réelle de GitHub. Il vérifie le compte propriétaire, l'identité du dépôt, le HEAD local propre égal au HEAD distant, le membre unique et son identité, la cohérence de surface Git et la liaison V10 commise correspondant à cette visibilité. Il refuse une surface à profil privé limité devenue publique. Il ne transforme ni la liaison ni le profil.

Exemple PS7 (choisir le dépôt et un nouveau chemin de plan privé, hors des clones) :

```powershell
Set-Location 'C:\mycode\Kristal\Kristal-Manager'
$Observation = Join-Path $env:LOCALAPPDATA ('Kristal\VisibilityObservations\visibility-' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '.json')
py -3 -m kristal_manager.visibility_observation --repository 'kristal-EXEMPLE' --clones 'C:\mycode\Kristal\Kristal-GitHub' --out $Observation
```

Remplacer `EXEMPLE` par le slug réel. Le fichier privé obtenu contient une observation exacte, son digest, le digest de l'ancien registre et un **registre V2 candidat** entier, avec une seule visibilité changée. Il n'établit ni qualification ni autorisation et ne modifie pas le pointeur actif. Il ne doit jamais être publié dans GitHub, même si le dépôt visé est public (il contient aussi des routes privées).

### Adoption ultérieure du candidat (non automatisée dans ce pack)

Une adoption dédiée doit :
1. Fermer Manager, Updater, Light et tous les processus pouvant écrire dans les clones ou le registre.
2. Relire le pointeur actif et le registre V2 source; vérifier leur concordance avec `old_registry_digest`. Refaire une observation fraîche et vérifier l'égalité exacte du plan et de son empreinte; ne jamais recycler un plan si HEAD, visibilité, binding ou registre a changé.
3. Vérifier la décision propriétaire et la qualification/publication distinctes applicables; l'observation elle-même n'en fait pas foi.
4. Conserver hors Git les deux fichiers exacts `registry-v2.json` et `active-registry.json` et vérifier les octets sauvegardés. Valider intégralement le registre candidat (127 identités, routes, digest).
5. Effectuer une transaction de mise à jour locale des deux fichiers : installer le nouveau registre V2 et un pointeur vers **ce même chemin absolu** avec le nouveau `registry_digest`, puis relire et valider les deux. Consigner le journal. En cas d'interruption ou d'échec, conserver le dossier de sauvegarde et restaurer les deux fichiers ensemble uniquement après vérification du conflit. Le pointeur de digest arbitrairement modifié est bloqué.
6. Régénérer explicitement les catalogues observés Light et R9. Ne jamais ajouter un dépôt nouvellement privé dans un catalogue public.

Le script d'adoption de visibilité après examen propriétaire reste à fournir avant l'usage de cette opération. **Ne pas éditer manuellement le digest, le pointeur ou la visibilité du registre pour débloquer une divergence.** Tant que le nouveau régime n'est pas adopté, un écart avec GitHub bloque les chemins d'écriture privés; le Manager permet toujours les observations locales. Rien dans ce pack ne lève les contrôles de publication publique.
