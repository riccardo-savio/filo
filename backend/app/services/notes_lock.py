"""
The one lock every notes write and the session end take.

pysqlite opens its transaction only at the first write, so the reads that
``notes_store.apply_llm_ops`` resolves the LLM's ops against hold no database
lock: a user edit committed in between would be overwritten. Serialising every
notes writer (and ``checklist_store.mark_ended``, so no LLM write lands on an
ended session) on this process-wide lock closes that window. It lives in its
own module so both stores can import it without importing each other.
"""

import threading

NOTES_WRITE_LOCK = threading.Lock()
