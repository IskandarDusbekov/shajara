from django.apps import AppConfig


class ShajaraConfig(AppConfig):
    name = 'shajara'

    def ready(self):
        from . import activity  # noqa: F401  (connects the login/logout signal receivers)
        from django.core.signals import got_request_exception
        from .maintenance import on_request_exception
        got_request_exception.connect(on_request_exception, dispatch_uid="shajara-error-alert")
