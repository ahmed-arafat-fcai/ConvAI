# ConvAI Documentation

ConvAI is preserved as a **technical reference and learning resource for the
CONVIA team**. It is not a production-ready application. The documents below
describe the code **as it exists**, distinguishing wired components from
unwired, legacy, and missing functionality.

New here? Read in this order:

1. [`../README.md`](../README.md) — repository overview, setup, and warnings.
2. [`architecture/01-system-overview.md`](architecture/01-system-overview.md) — what ConvAI is and how the pieces fit.
3. [`reference/convia-mapping.md`](reference/convia-mapping.md) — what CONVIA can reuse, study, or must implement differently.
4. [`reference/lessons-learned.md`](reference/lessons-learned.md) — technical lessons from this codebase.

## Architecture (as-built)

| Document | Contents |
| --- | --- |
| [`architecture/01-system-overview.md`](architecture/01-system-overview.md) | Purpose, system context, logical layers, runtime topology, ingress paths, integrations, technology stack, reference diagrams. |
| [`architecture/02-component-architecture.md`](architecture/02-component-architecture.md) | Component inventory, dependency graph, module contracts, state/config contracts, wiring matrix. |
| [`architecture/03-business-workflows.md`](architecture/03-business-workflows.md) | Customer conversation, voice placement, receipt verification, HITL, campaigns, executive reporting — including disconnected steps. |
| [`architecture/04-sequence-diagrams.md`](architecture/04-sequence-diagrams.md) | Mermaid sequence diagrams of the actual implementation paths. |
| [`architecture/05-database-architecture.md`](architecture/05-database-architecture.md) | Inferred entity model, table catalogue, checkpoints, status vocabularies, missing migrations. |
| [`architecture/06-technical-analysis.md`](architecture/06-technical-analysis.md) | Strengths, risks, security review, unknowns, consolidated implemented-vs-missing matrix, evidence index. |
| [`architecture/assets/`](architecture/assets/) | Preserved original architecture PNGs (`convai-system-architecture-overview.png`, `convai-architecture-flowchart.png`). |

## Reference material for CONVIA

| Document | Contents |
| --- | --- |
| [`reference/convia-mapping.md`](reference/convia-mapping.md) | Reusable concepts, implementations worth studying, legacy-only code, incomplete components, missing capabilities, and how CONVIA should apply them differently. |
| [`reference/legacy-modules.md`](reference/legacy-modules.md) | Apparently unused or superseded modules: responsibilities, dependencies, wiring evidence, and why they are reference-only. |
| [`reference/lessons-learned.md`](reference/lessons-learned.md) | Practical lessons on workflow design, LLM reliability, data, security, and operations. |

## Development, testing, operations, decisions

| Document | Contents |
| --- | --- |
| [`development/setup.md`](development/setup.md) | Configuration, dependency installation, supported Python versions, running components locally, safe test execution, manual-script hazards. |
| [`testing/test-strategy.md`](testing/test-strategy.md) | Automated unit tests, offline guarantees, coverage and gaps, test categories, manual integration scripts. |
| [`operations/runbook.md`](operations/runbook.md) | Entry points, required configuration, health checks, failure modes, deployment gaps, Docker review notes. |
| [`decisions/0001-scope-and-non-goals.md`](decisions/0001-scope-and-non-goals.md) | Record of the repository-preparation scope: what was intentionally changed and what was intentionally left untouched. |
| [`REPOSITORY_PREPARATION_PROGRESS.md`](REPOSITORY_PREPARATION_PROGRESS.md) | Phase-by-phase log of repository preparation changes and verification. |

## Project policies (repository root)

- [`../SECURITY.md`](../SECURITY.md) — credential handling, rotation notice, vulnerability reporting.
- [`../CONTRIBUTING.md`](../CONTRIBUTING.md) — contribution guidance for a reference repository.

## Status legend used across the architecture docs

| Marker | Meaning |
| --- | --- |
| **Wired** | Code is reachable from a documented runtime entry point and executes on the normal path. |
| **Unwired** | Code exists and is callable, but no runtime entry point calls it. |
| **Manual** | Only reachable by running a script or CLI deliberately; may have external side effects. |
| **Missing** | Behaviour implied by names, prompts, or claims, with no implementation. |

> **Do not treat any component as production-ready because it exists in this
> repository.** See [`reference/convia-mapping.md`](reference/convia-mapping.md)
> for the reference-only caveats.
