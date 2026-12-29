# Vérification des reçus privés — proposition d'adoption

Ce document et le module `private_publication_gate.py` proposent un **garde de transport privé**, et non une nouvelle autorité normative ou un qualificateur. Rien n'enrôle de clé, ne délivre de reçu, ne modifie la visibilité, n'active de Kristal et ne réutilise l'ancien parcours public C1/C2. L'adoption de ce protocole par les autorités propriétaires et leur enrôlement indépendant sont requis.

## Parcours

1. Le Manager observe les deux arbres Git exacts, vérifie la continuité et l'absence de retraits et de changement de profil. Le lanceur génère `publication-requests/<repo>-<commit>.json` dans la session, même pour un commit préparé avant ce correctif. Il ne pousse rien.
2. L'autorité de qualification examine le SHA exact et la demande, produit une **preuve indépendante réelle**, et signe le reçu de qualification.
3. L'autorité d'autorisation (clé différente) examine la demande et le reçu signé, signe sa décision. Elle maintient également un registre de révocations signé et en cours de validité.
4. Le poste de publication reçoit les clés publiques et leur empreinte de confiance par un canal propriétaire indépendant. Les clés privées ne sont jamais copiées sur ce poste.
5. Le lanceur recalcule la demande à partir des objets Git, vérifie les signatures, l'échéance, la preuve et les révocations, puis demande une confirmation distincte du push. Il revérifie avant le push et vérifie le SHA distant ensuite.

## Enrôlement prohibé implicitement

Configurer `KRISTAL_PRIVATE_POLICY_DIR` (hors des sources, des sessions et des clones Git) et `KRISTAL_PRIVATE_TRUST_PIN` (empreinte du JSON canonique de `trust.json` reçue d'une autorité indépendante). Ne pas fabriquer de clé ou de preuve à partir de l'exemple ni calculer un pin d'un fichier non vérifié pour faire disparaître un blocage. Le pack ne fournit **aucun** `trust.json`, certificat, signataire ou reçu réel. Le module requiert `cryptography>=42` pour vérifier les signatures; aucun paquet n'est installé automatiquement.

Le format candidat utilise les octets UTF-8 de `json.dumps(payload,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False)` et SHA-256 préfixé par `sha256:`. Les clés Ed25519 brutes (32 octets) et signatures sont en base64. Toute signature est un objet à deux champs `payload`, `signature`. Horodatage UTC ISO 8601 avec `Z` final, durée de validité explicite. Pas de doublons JSON. Les exemples ci-dessous sont des **types de champs**, pas des reçus prêts à utiliser.

| Fichier privé | Champs exacts |
|---|---|
| `trust.json` | `format=kristal.private-publication-trust/0.1-candidate`, `policy_id`, `qualifier_public_key`, `approver_public_key`, `allowed_repositories` (liste de véritables owner/repo, pas de wildcard) |
| `revocations.json` (signé approbateur) | `format=kristal.private-publication-revocations/0.1-candidate`, `policy_id`, `revoked_receipt_ids`, `issued_at`, `expires_at` |
| `qualifications/<SHA>.json` (signé qualificateur) | `format=kristal.private-publication-qualification/0.1-candidate`, `policy_id`, `receipt_id`, `request_digest`, `result=PASS`, `evidence_digest`, `issued_at`, `expires_at` |
| `evidence/<hex SHA256>.json` | Octets exacts de la preuve indépendante couverte par `evidence_digest`. |
| `authorizations/<SHA>.json` (signé approbateur) | `format=kristal.private-publication-authorization/0.1-candidate`, `policy_id`, `receipt_id`, `request_digest`, `qualification_receipt_digest` (empreinte canonique de l'enveloppe signée), `decision=AUTHORIZE`, `issued_at`, `expires_at` |

Les preuves restent indépendantes. Le vérificateur contrôle leur provenance cryptographique sous le pin et leur liaison à la demande; il ne se substitue pas à la décision de l'autorité qui a examiné le candidat. Tant que l'adoption, les clés de confiance ou les reçus manquent, la publication est bloquée et le commit reste local.

**Reprise K-Money** : fermer l'ancien lanceur sans pousser, ouvrir le nouveau, cliquer « Reprendre session… », choisir le `session.json` du lot contenant le commit préparé, puis « Publier les commits… ». Aucun rebuild, reset ou nouveau commit n'est requis. La demande ne sera créée que si l'examen de la continuité du commit passe. Un champ de référence libre n'autorise plus le push.
