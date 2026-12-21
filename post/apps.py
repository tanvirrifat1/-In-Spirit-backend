from django.apps import AppConfig


class PostConfig(AppConfig):
    name = 'post'

    def ready(self):
        # import signal handlers
        import post.signals