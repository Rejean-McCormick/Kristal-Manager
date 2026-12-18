# Projections documentaires des hôtes privés

L'outil `kristal_manager.github_federation_docs` consomme le registre local Manager vérifié. Les 45 destinations et leurs membres ne sont pas inscrits dans un nouveau référentiel; seules les projections documentaires privées sont produites.

## Générer maintenant, sans modification des clones

Depuis la racine Manager, PowerShell 7 :

```powershell
$Out = Join-Path "$env:LOCALAPPDATA\Kristal\github-federation" ("docs-" + (Get-Date -Format "yyyyMMdd-HHmmss"))
py -3 -m kristal_manager.github_federation_docs generate --out $Out
```

Le dossier privé contient `plan.json`, 5 fichiers candidats par dépôt
(`README.md`, `AGENTS.md`, `docs/FEDERATED_HOST.md`, `docs/ai/INDEX.md`, `docs/ai/AI_CONTEXT.md`)
et `HUB-DOCUMENTATION-CANDIDATE.md`, à examiner côté hub privé sans adoption automatique.
La génération conserve le texte propriétaire, ajoute un bloc marqué et ne touche pas Git.
Elle refuse les identités divergentes ou clones sales. `--only <repo>` limite le périmètre.

## Appliquer après Bootstrap

Les manifestes Bootstrap doivent être le premier commit d'adoption au-dessus
de la migration. Ne pas appliquer cette documentation avant leur pose.
Si le HEAD a changé, régénérer dans un nouveau dossier. Après revue :

```powershell
$Out = Join-Path "$env:LOCALAPPDATA\Kristal\github-federation" ("docs-" + (Get-Date -Format "yyyyMMdd-HHmmss"))
py -3 -m kristal_manager.github_federation_docs generate --out $Out
if ($LASTEXITCODE -ne 0) { throw "Generation refusee" }
$Plan = Join-Path $Out "plan.json"
$Doc = Get-Content -LiteralPath $Plan -Raw | ConvertFrom-Json
py -3 -m kristal_manager.github_federation_docs apply --plan $Plan --confirm-digest $Doc.digest
```

La pose vérifie de nouveau le registre, HEAD, les octets et le ledger hôte local;
elle sauvegarde les documents remplacés et ne fait ni git add, commit ni push.
Revoir les fichiers dans les clones, puis décider séparément d'un commit et
d'un push privé. Les clones modifiés doivent être examinés/commités ou
restaurés avant une autre opération de Manager. La doc ne vérifie pas les ACL
actuelles à elle seule et ne peut ni autoriser un push ni être exportée vers un
dépôt public. Aucun ajout au canon, aux preuves ni aux manifests hôtes.

Tests : `python -m unittest discover -s tests -p test_github_federation_docs.py -v`.
Les six tests couvrent la préservation du texte, la génération sans mutation,
le verrou d'ordre Bootstrap, une pose locale, un candidat altéré et un plan
périmé. Le hub reste sous contrôle explicite de son propriétaire.
