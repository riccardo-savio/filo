"""Create the wiki skeleton and its git repository (idempotent)."""

import logging
import shutil
from pathlib import Path

from app.services.wiki_files import build_index
from app.services.wiki_git import WikiGit, WikiGitError

log = logging.getLogger(__name__)

WIKI_MD_DEFAULT = """# Regole del wiki

Questo wiki è mantenuto da Filo a partire dalle riunioni. Le regole qui sotto
guidano il modello che aggiorna le pagine.

- Le pagine stanno in `pagine/` e hanno un frontmatter con i campi `tipo`,
  `sintesi`, `fonti` e `aggiornata`.
- Crea una pagina per ogni persona, progetto, organizzazione o tema ricorrente
  che vale la pena seguire tra una riunione e l'altra.
- Preferisci aggiornare una pagina esistente invece di crearne una quasi
  duplicata.
- Collega le pagine tra loro con `[[Nome]]`.
- Per ogni fatto nuovo cita la riunione: `([[riunioni/…]])`.
- Non cancellare mai righe esistenti: se un fatto è superato, marcalo con
  `(superata il AAAA-MM-GG: …)`.
- Conserva il testo scritto a mano.
- Scrivi in italiano, in modo breve e fattuale.
"""

# Obsidian's per-device UI state and its trash folder are not wiki content.
GITIGNORE_DEFAULT = ".obsidian/workspace*.json\n.trash/\n"

_COMMIT_MESSAGE = "Wiki: struttura iniziale"
_GITIGNORE_MESSAGE = "Wiki: .gitignore"


def ensure_wiki(root: Path) -> WikiGit:
    root.mkdir(parents=True, exist_ok=True)
    for sub in ("riunioni", "trascrizioni", "pagine"):
        (root / sub).mkdir(exist_ok=True)
    wiki_md = root / "WIKI.md"
    if not wiki_md.exists():
        wiki_md.write_text(WIKI_MD_DEFAULT, encoding="utf-8")
    index = root / "index.md"
    if not index.exists():
        index.write_text(build_index(root / "pagine"), encoding="utf-8")
    log_md = root / "log.md"
    if not log_md.exists():
        log_md.write_text("# Diario\n", encoding="utf-8")
    gitignore = root / ".gitignore"
    new_gitignore = not gitignore.exists()
    if new_gitignore:
        gitignore.write_text(GITIGNORE_DEFAULT, encoding="utf-8")

    git = WikiGit(root)
    if shutil.which("git") is not None:
        try:
            if not (root / ".git").exists():
                git.init()
                git.commit(
                    ["WIKI.md", "index.md", "log.md", ".gitignore"], _COMMIT_MESSAGE
                )
            elif new_gitignore:
                git.commit([".gitignore"], _GITIGNORE_MESSAGE)
        except WikiGitError as exc:
            log.warning("wiki git setup failed: %s", exc)
    if not git.available():
        log.warning("git not available: wiki files are created but not versioned")
    return git
