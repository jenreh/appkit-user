import reflex as rx
from reflex.plugins import RadixThemesPlugin, SitemapPlugin

# Reflex reads this file before the app. appkit-user needs its settings when it is
# imported, so they are loaded here.
import notes_app.configuration  # noqa: F401

config = rx.Config(
    app_name="notes_app",
    # The other example uses port 8000, so both can run at the same time.
    backend_port=8010,
    # The links and icons of the app use the styles of Radix.
    plugins=[RadixThemesPlugin()],
    # All pages need a login, so there is nothing for search engines.
    disable_plugins=[SitemapPlugin],
)
