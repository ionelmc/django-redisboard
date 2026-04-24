from django.db import migrations
from django.db import models


class Migration(migrations.Migration):
    dependencies = [
        ('redisboard', '0005_config'),
    ]

    operations = [
        migrations.AlterField(
            model_name='redisserver',
            name='password',
            field=models.CharField(
                blank=True,
                help_text='You can also specify the password here (the field is masked).',
                max_length=500,
                null=True,
                verbose_name='Password',
            ),
        ),
    ]
