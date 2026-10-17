from app.domain.errors import LlmUnavailable


class FakeLlm:
    """Scripted LLM: set `reply` to a string or a callable(messages) -> str; calls are recorded."""

    def __init__(self):
        self.reply = "resposta padrão"
        self.fail = False
        self.calls: list[dict] = []

    def complete(self, config, messages, temperature):
        self.calls.append({"config": config, "messages": messages, "temperature": temperature})
        if self.fail:
            raise LlmUnavailable("simulated outage")
        return self.reply(messages) if callable(self.reply) else self.reply
