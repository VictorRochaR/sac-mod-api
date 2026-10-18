class Committing:
    """Runs a use case, then commits (or rolls back) in the same thread.

    FastAPI runs each dependency and the endpoint as separate thread-pool jobs. If the
    commit were left to a dependency's cleanup, a finished request would keep its
    database connection while it waits for a free thread, and under load every thread
    ends up waiting for a connection that only a waiting request can release. Committing
    here means a connection is only ever held by a thread that is actively running.
    """

    def __init__(self, use_case, session):
        self._use_case = use_case
        self._session = session

    def execute(self, *args, **kwargs):
        try:
            result = self._use_case.execute(*args, **kwargs)
        except Exception as exc:
            if getattr(exc, "persist_on_error", False):
                self._session.commit()  # e.g. the audit-log entry of a failed LLM call
            else:
                self._session.rollback()
            raise
        self._session.commit()
        return result
