"""Mensagens iniciadas pelo NICKEL (lembretes): WhatsApp, notificação no desktop e GUI aberta."""

from __future__ import annotations

from typing import TYPE_CHECKING

from nickel.core.desktop import desktop_notify

if TYPE_CHECKING:  # pragma: no cover
    from nickel.services import Services


class Outbound:
    def __init__(self, services: "Services") -> None:
        self.services = services

    async def notify(self, text: str, *, channel: str = "lembrete") -> bool:
        """Entrega por todos os canais disponíveis. False se nenhum alcançou o usuário."""
        settings = self.services.settings
        # Com a GUI aberta, o evento de auditoria de quem chamou vira um aviso na tela.
        delivered = self.services.audit.has_subscribers()
        if self.services.whatsapp is not None:
            delivered = await self.services.whatsapp.send_text(text) or delivered
        if settings.voice_notify:
            url = f"http://{settings.host}:{settings.port}/#/lembretes"
            delivered = await desktop_notify("NICKEL", text, url) or delivered
        if delivered:
            self.services.conversations.add(
                "assistant", text, channel=channel, conversation=self.services.active_conversation()
            )
        self.services.audit.record("outbound", channel, "ok" if delivered else "undelivered", {"text": text})
        return delivered
