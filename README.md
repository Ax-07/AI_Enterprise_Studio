# AI Enterprise Studio

> **Prototype historique — développement arrêté.** Cette implémentation distincte est conservée pour documenter les expérimentations d'orchestration et d'automatisation avec n8n. Le projet de référence est [AI Enterprise Studio](https://github.com/Ax07-AI/ai-enterprise-studio).

**Orchestration d'agents IA · Automatisation n8n · Connecteurs Python · Supervision**

Projet personnel de recherche et développement consacré à une plateforme locale d'intelligence artificielle appliquée aux activités d'une entreprise. Le moteur planifie des missions, mobilise des agents et des outils, conserve les traces d'exécution et encadre les autorisations et budgets.

## Aperçu

- Organisation des objectifs, missions et tâches d'agents spécialisés.
- Gestion de la mémoire, des preuves, des incidents et de la reprise après interruption.
- Pont Python vers n8n avec trois workflows bornés : santé, métriques et comparaison de marchés.
- Interface campus et console de supervision locale.
- Bac à sable Docker, tests unitaires et tests d'intégration.

## Architecture

```mermaid
flowchart TD
    U[Interface locale et propriétaire] --> S[Serveur Python]
    S --> M[Moteur de missions et agents]
    M --> G[Contrôles autorisations et budgets]
    G --> C[Connecteurs autorisés]
    C --> B[Pont n8n et webhooks authentifiés]
    B --> N[Workflows n8n dans Docker]
    M --> DB[État et journal SQLite]
    DB --> U
```

**Stack :** Python · SQLite · JavaScript · n8n · Docker Compose · GitHub Actions.

## Organisation du dépôt

| Répertoire | Rôle |
| --- | --- |
| [V01](AI_Enterprise_Studio_V01) | Première version conservée |
| [V02](AI_Enterprise_Studio_V02) | Évolution du moteur et premières intégrations |
| [V03](AI_Enterprise_Studio_V03) | Campus, supervision et intégration opérationnelle V3.0.2 |

## Installation et démonstration

Python 3.11+ est indiqué pour V03. Les versions historiques sont conservées ; ne pas superposer une installation existante et une nouvelle installation. Pour explorer le campus sans worker ni commandes opérationnelles, suivre le mode aperçu décrit dans la documentation.

- [Procédure de déploiement Git V3.0.2](AI_Enterprise_Studio_V03/DEPLOIEMENT_GIT_V302.md)
- [Installation et mode aperçu](AI_Enterprise_Studio_V03/INSTALLATION_CAMPUS.md)
- [Configuration n8n](AI_Enterprise_Studio_V03/n8n/INSTALLATION_N8N.txt)

## Preuves techniques

| Élément | Source |
| --- | --- |
| Contrats et appels n8n | [n8n_bridge.py](AI_Enterprise_Studio_V03/n8n_bridge.py) |
| Déploiement local n8n | [compose.yaml](AI_Enterprise_Studio_V03/n8n/compose.yaml) |
| Workflow authentifié | [aes_health.json](AI_Enterprise_Studio_V03/n8n/aes_health.json) |
| Test d'intégration réel n8n | [smoke_n8n_real.py](AI_Enterprise_Studio_V03/smoke_n8n_real.py) |
| Validation automatisée | [Workflow CI](.github/workflows/command-center-tests.yml) · [Exécutions](https://github.com/Ax-07/AI_Enterprise_Studio/actions) |

## État du projet et limites

Il s'agit d'une plateforme expérimentale locale. Les workflows n8n sont volontairement limités ; les preuves et simulations ne doivent pas être interprétées comme des ventes réelles ou une autonomie complète. Distinguer les validations CI, les démonstrations et une installation opérationnelle réelle. Consulter le [bilan V3.0.2](AI_Enterprise_Studio_V03/BILAN_V302.md) et la [cartographie des capacités](AI_Enterprise_Studio_V03/CAMPUS_CAPABILITIES.md) avant toute affirmation de mise en service.

Les configurations locales, bases de données et secrets ne doivent jamais être publiés.
