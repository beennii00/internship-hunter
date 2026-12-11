"""Windows notifications (the small pop-ups in the corner of the screen). Clicking one opens the app on the right page.

Uses only what Windows already has (PowerShell + the built-in notification API): nothing to install. Texts that come
from outside (an email's summary, a company name) are XML-escaped and handed over in an environment variable, never
pasted into the command, so they cannot run anything."""
import logging
import os
import subprocess
import sys
from xml.sax.saxutils import escape, quoteattr

log = logging.getLogger("notify")
APP = "http://localhost:3000"
_PS = ("[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null;"
       "[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] > $null;"
       "$x = New-Object Windows.Data.Xml.Dom.XmlDocument; $x.LoadXml($env:IH_TOAST);"
       "$id = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe';"
       "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($id).Show("
       "[Windows.UI.Notifications.ToastNotification]::new($x))")


def toast_xml(title: str, body: str, page: str = "/") -> str:
    return (f"<toast activationType=\"protocol\" launch={quoteattr(APP + page)}><visual><binding template=\"ToastGeneric\">"
            f"<text>{escape(title[:120])}</text><text>{escape(body[:300])}</text></binding></visual></toast>")


def send(db, title: str, body: str, page: str = "/") -> None:
    """Shows a notification if you have them on (Settings -> Envío). Never raises: a notice must not stop the work."""
    from . import settings_store
    if sys.platform != "win32" or os.environ.get("IH_NO_NOTIFY") or not settings_store.get(db, "notifications"):
        return
    try:
        subprocess.Popen(["powershell", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-Command", _PS],
                         env={**os.environ, "IH_TOAST": toast_xml(title, body, page)},
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as e:
        log.warning("notification not shown: %s", e)
