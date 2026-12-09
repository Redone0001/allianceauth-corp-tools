from pathlib import Path

from django.apps import AppConfig
from django.conf import settings

from . import __version__


class CorpToolsConfig(AppConfig):
    name = 'corptools'
    label = 'corptools'

    verbose_name = f"Corp Tools v{__version__}"

    def ready(self):
        from . import \
            signals  # NOQA - Loading Signals after models are loaded.

        # Search this directory after site templates and before installed apps,
        # so the group requests page can extend Auth's template in any app order.
        overrides = Path(self.path, "template_overrides")
        for backend in settings.TEMPLATES:
            if backend["BACKEND"] == "django.template.backends.django.DjangoTemplates":
                directories = backend.get("DIRS", [])
                if overrides not in directories:
                    backend["DIRS"] = [*directories, overrides]
