"""
Seed the database with a default Italian template on first run.

Idempotent — if the template already exists (by name), it is left alone so
local tweaks aren't clobbered across restarts.
"""

import logging
import uuid
from typing import Any

from app.core.db import SessionLocal
from app.models.template import Template

log = logging.getLogger(__name__)


DEFAULT_TEMPLATES: list[dict[str, Any]] = [
    {
        "name": "Prima call commerciale",
        "items": [
            {
                "title": "Presentazione azienda",
                "description": "Chi siamo, cosa facciamo, mercato di riferimento.",
            },
            {
                "title": "Comprensione del business del cliente",
                "description": "Settore, dimensioni, contesto operativo.",
            },
            {
                "title": "Pain points",
                "description": "Problemi operativi, colli di bottiglia, rischi.",
            },
            {
                "title": "Proposta di valore",
                "description": "Come la nostra offerta risponde ai pain points.",
            },
            {
                "title": "Budget e timing",
                "description": "Budget disponibile, tempistiche decisionali.",
            },
            {
                "title": "Prossimi passi",
                "description": "Follow-up, demo, invio materiali, prossima call.",
            },
        ],
    },
    {
        "name": "Demo Claude Code",
        "items": [
            {
                "title": "Cos'è Claude Code",
                "description": "CLI agentica di Anthropic per lo sviluppo software: legge, scrive ed esegue codice nel terminale.",
            },
            {
                "title": "Dove gira",
                "description": "Terminale (CLI), estensioni IDE (VS Code, JetBrains), app desktop Mac/Windows e web app.",
            },
            {
                "title": "Modelli e contesto",
                "description": "Famiglia Claude 4 (Opus, Sonnet, Haiku) con finestra di contesto fino a 1M token.",
            },
            {
                "title": "Esplorazione del codebase",
                "description": "Lettura file, ricerca semantica, grep, navigazione di repo grandi senza pre-indicizzazione.",
            },
            {
                "title": "Modifica ed esecuzione",
                "description": "Edit puntuali, creazione file, esecuzione di comandi bash e test direttamente dall'agente.",
            },
            {
                "title": "Plan mode e permessi",
                "description": "Pianificazione esplicita prima di agire e controllo granulare delle autorizzazioni sui comandi.",
            },
            {
                "title": "Memoria persistente (CLAUDE.md)",
                "description": "File CLAUDE.md a livello repo e utente per istruzioni durevoli; auto-memory tra sessioni.",
            },
            {
                "title": "Skills",
                "description": "Capacità riutilizzabili (es. brainstorming, TDD, debugging, code review) attivate on-demand.",
            },
            {
                "title": "Subagents e parallelizzazione",
                "description": "Agenti specializzati (explore, plan, code review) lanciabili in parallelo su task indipendenti.",
            },
            {
                "title": "MCP server e integrazioni",
                "description": "Connessione a sistemi esterni (Jira, Atlassian, GitHub, DB) tramite Model Context Protocol.",
            },
            {
                "title": "Hooks e slash command",
                "description": "Automazioni su eventi (pre-commit, on-stop) e comandi personalizzati per workflow ricorrenti.",
            },
            {
                "title": "Git, PR e code review",
                "description": "Commit, gestione branch, apertura PR e review multi-agente (ultrareview, security-review).",
            },
            {
                "title": "Casi d'uso aziendali",
                "description": "Sviluppo feature, debugging, refactoring, onboarding, documentazione, migrazioni.",
            },
            {
                "title": "Sicurezza e governance",
                "description": "Sandbox, permessi per tool, audit dei comandi, possibilità di self-hosting dei modelli.",
            },
        ],
    },
]


def seed_default_templates() -> None:
    with SessionLocal() as db:
        for tpl in DEFAULT_TEMPLATES:
            existing = db.query(Template).filter_by(name=tpl["name"]).first()
            if existing is not None:
                continue
            db.add(
                Template(
                    id=str(uuid.uuid4()),
                    name=tpl["name"],
                    items=tpl["items"],
                )
            )
            log.info("seeded template: %s", tpl["name"])
        db.commit()
