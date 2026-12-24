"""Notificações e links no desktop: toast nativo no Windows, `notify-send`/`xdg-open` no Linux."""

from __future__ import annotations

import asyncio
import os
import shutil
import sys
import webbrowser

from nickel.core.host import NO_WINDOW

TOAST_TIMEOUT = 15.0

# O texto vai por variável de ambiente e é escapado como XML: nunca entra no código do script.
# O AppID é o do Windows PowerShell, que já vem registrado; um AppID próprio exigiria um atalho instalado.
_TOAST_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null
$title = [Security.SecurityElement]::Escape($env:NICKEL_TOAST_TITLE)
$body = [Security.SecurityElement]::Escape($env:NICKEL_TOAST_BODY)
$url = [Security.SecurityElement]::Escape($env:NICKEL_TOAST_URL)
$launch = if ($url) { " activationType='protocol' launch='$url'" } else { '' }
$xml = New-Object Windows.Data.Xml.Dom.XmlDocument
$xml.LoadXml("<toast$launch><visual><binding template='ToastGeneric'><text>$title</text><text>$body</text></binding></visual></toast>")
$app = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($app).Show([Windows.UI.Notifications.ToastNotification]::new($xml))
"""


def notifications_available() -> bool:
    return bool(shutil.which("powershell.exe" if sys.platform == "win32" else "notify-send"))


async def desktop_notify(title: str, body: str, url: str = "") -> bool:
    """Mostra a notificação. False se o sistema não tem como mostrar ou recusou."""
    if not notifications_available():
        return False
    env = None
    if sys.platform == "win32":
        command = ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", _TOAST_SCRIPT]
        env = {**os.environ, "NICKEL_TOAST_TITLE": title, "NICKEL_TOAST_BODY": body[:400], "NICKEL_TOAST_URL": url}
    else:
        command = ["notify-send", "-a", "NICKEL", title, body]
    try:
        process = await asyncio.create_subprocess_exec(
            *command,
            env=env,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
            creationflags=NO_WINDOW,
        )
        return await asyncio.wait_for(process.wait(), TOAST_TIMEOUT) == 0
    except asyncio.TimeoutError:
        process.kill()
        return False
    except OSError:
        return False


async def open_link(url: str) -> None:
    """Abre um link http(s) no navegador padrão."""
    if url.startswith(("http://", "https://")):
        await asyncio.to_thread(webbrowser.open, url)
