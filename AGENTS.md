<!-- koa-multilingual-v6-20261129:begin -->
> **Référence de développement multilingue :** [Architecture multilingue du dépôt](docs/MULTILINGUE_ARCHITECTURE.md). Elle décrit le fonctionnement cible achevé et prévaut sur les anciennes orientations linguistiques. Les [adaptations et vérifications du code](docs/CODE_A_METTRE_A_JOUR_MULTILINGUE.md) sont suivies séparément. Les états de version, preuves historiques, verrous et contrats d’exécution propriétaires restent inchangés.
<!-- koa-multilingual-v6-20261129:end -->

# Agent navigation — Kristal Manager

Ce fichier ajoute des consignes de navigation. Il ne remplace aucun contrat ni preuve propriétaire.

## Avant de modifier quoi que ce soit

1. Lire [`docs/ai/INDEX.md`](docs/ai/INDEX.md) et [`docs/ai/AI_CONTEXT.md`](docs/ai/AI_CONTEXT.md).
2. Identifier le fichier propriétaire de l’autorité, le profil adopté et le périmètre exact.
3. Ne jamais traiter une capture SmartDump comme un état de déploiement ou un commit vérifié.
4. Séparer observation, validation native, qualification indépendante, publication et activation.
5. Préserver sources, preuves, versions et sauvegardes; ne pas promouvoir les nouveaux résultats sans revue explicite.

**Périmètre spécifique :** Manager gère les inventaires et vérifications locales. Le Framework, les propriétaires des Kristals et les qualificateurs indépendants conservent leurs autorités.

**Vérifications pertinentes :**
- `python -m kristal_manager verify "<chemin-local-kristal>"`
- `python -m kristal_manager scan "<racine-des-kristals>"`

Les règles historiques et consignes de portée plus étroite du dépôt priment sur cet index généré.


<!-- c3-foundations-final-20261204 -->
## C3 foundation handoff
Read `docs/ai/C3_FOUNDATIONS_HANDOFF.md` before cross-component changes. The canonical ecosystem constitution is in Kristal Framework `docs/ai/KRISTAL_ECOSYSTEM_AI_INSTRUCTIONS.md`. Owner adoption and native version-specific contracts remain authoritative. Conversation numbers are not historical software trust-gate names.


## Fédération GitHub privée — parcours opérationnel du 18 décembre 2026
Lire [GITHUB_FEDERATION_MANAGER.md](docs/GITHUB_FEDERATION_MANAGER.md) puis [FEDERATED_DOCUMENTATION.md](docs/FEDERATED_DOCUMENTATION.md).
Utiliser le registre local Manager vérifié pour résoudre les destinations; ne pas inférer de routage à partir des noms ni divulguer sa cartographie privée. Avant une copie locale, vérifier l'adoption des manifestes hôtes Bootstrap et le plan. Avant une mise à jour documentaire des clones, poser d'abord Bootstrap; une projection générée ne vaut ni qualification ni autorisation. Le moteur public historique reste distinct.
