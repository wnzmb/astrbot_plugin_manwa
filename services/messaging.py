"""统一消息输出：唯一的 event.plain_result / chain_result 出口。"""

import astrbot.api.message_components as Comp


class MessagingService:
    def __init__(self, settings, text):
        self.settings = settings
        self.text = text

    def plain(self, event, text):
        safe = self.text.safe_text(text, self.settings.convert_title)
        return event.plain_result(safe)

    def chain(self, event, components):
        safe = []
        for component in components:
            if isinstance(component, Comp.Plain):
                safe.append(
                    Comp.Plain(
                        self.text.safe_text(
                            getattr(component, "text", ""), self.settings.convert_title
                        )
                    )
                )
            else:
                safe.append(component)
        return event.chain_result(safe)

    def file(self, event, path, note=""):
        components = []
        if note:
            components.append(Comp.Plain(note))
        components.append(Comp.File(file=str(path), name=path.name))
        return self.chain(event, components)
