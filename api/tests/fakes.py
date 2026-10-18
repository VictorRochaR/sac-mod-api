from app.domain.errors import LlmUnavailable


class FakeLlm:
    """Scripted LLM: set `reply` to a string or a callable(messages) -> str; calls are recorded."""

    def __init__(self):
        self.reply = "resposta padrão"
        self.fail = False
        self.on_call = None  # optional hook run at the start of every call
        self.calls: list[dict] = []

    def complete(self, config, messages, temperature):
        self.calls.append({"config": config, "messages": messages, "temperature": temperature})
        if self.on_call is not None:
            self.on_call()
        if self.fail:
            raise LlmUnavailable("simulated outage")
        return self.reply(messages) if callable(self.reply) else self.reply
