class TranslationError(Exception):
    def __init__(self, message, problems=()):
        self.problems = list(problems)
        detail = "; ".join(self.problems[:10])
        super().__init__(f"{message}: {detail}" if detail else message)
