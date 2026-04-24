from django.core.management.base import BaseCommand
from django.core.management.base import CommandError

from redisboard.encoders import SEPARATOR
from redisboard.encoders import decode_password
from redisboard.encoders import get_encoder
from redisboard.models import RedisServer


class Command(BaseCommand):
    help = (
        'Re-encode stored RedisServer passwords with the encoder configured '
        'via REDISBOARD_PASSWORD_ENCODER. Legacy plaintext values and values '
        'encoded with a different algorithm are migrated in-place.'
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Report what would change without writing to the database.',
        )

    def handle(self, *args, dry_run=False, **options):
        encoder = get_encoder()
        if encoder is None:
            raise CommandError(
                'REDISBOARD_PASSWORD_ENCODER is not configured — nothing to re-encode. '
                "Set it in settings (e.g. 'redisboard.encoders.FernetEncoder') before running this command."
            )
        target_prefix = f'{encoder.prefix}{SEPARATOR}'
        migrated = 0
        skipped = 0

        for server in RedisServer.objects.all():
            if not server.password:
                skipped += 1
                continue
            if server.password.startswith(target_prefix):
                skipped += 1
                continue
            raw = decode_password(server.password)
            new_value = encoder.wrap(raw)
            label = server.label or server.url
            if dry_run:
                self.stdout.write(f'[dry-run] would re-encode {label!r} with {encoder.prefix}')
            else:
                RedisServer.objects.filter(pk=server.pk).update(password=new_value)
                self.stdout.write(f're-encoded {label!r} with {encoder.prefix}')
            migrated += 1

        summary = f'{migrated} re-encoded, {skipped} skipped.'
        if dry_run:
            summary = f'[dry-run] {summary}'
        self.stdout.write(self.style.SUCCESS(summary))
