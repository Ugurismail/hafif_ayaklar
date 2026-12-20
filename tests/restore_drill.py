"""Offline rehearsal using only synthetic data in a temporary SQLite database."""

import gzip
import os
import secrets
import sqlite3
import sys
from contextlib import closing
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from PIL import Image


def seed(base):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    database = base / 'source.sqlite3'
    media = base / 'media'
    os.environ.update(
        DJANGO_SETTINGS_MODULE='hafifayaklar.settings', DJANGO_ENV='local',
        DATABASE_URL=f'sqlite:///{database}', DJANGO_SECRET_KEY=secrets.token_urlsafe(56),
        PYTHON_DOTENV_DISABLED='1',
    )
    import django
    from django.conf import settings
    from django.core.files.base import ContentFile
    from django.core.management import call_command
    from django.db import connections

    db = settings.DATABASES['default']
    if db['ENGINE'] != 'django.db.backends.sqlite3' or Path(db['NAME']) != database or database.exists():
        raise RuntimeError('Geçici SQLite doğrulanamadı.')
    settings.MEDIA_ROOT = media
    django.setup()
    from django.contrib.auth.models import User
    from django.contrib.contenttypes.models import ContentType
    from core.models import Answer, Message, Question, SavedCollection, SavedCollectionItem, SavedItem

    try:
        call_command('migrate', interactive=False, verbosity=0)
        author = User.objects.create_user(username='sample-author')
        reader = User.objects.create_user(username='sample-reader')
        question = Question.objects.create(user=author, question_text='Örnek başlık')
        answer = Answer.objects.create(user=author, question=question, answer_text='Deneme yazısı')
        Message.objects.create(sender=author, recipient=reader, body='Örnek özel mesaj')
        item = SavedItem.objects.create(
            user=reader, content_type=ContentType.objects.get_for_model(Answer), object_id=answer.pk,
        )
        group = SavedCollection.objects.create(user=reader, name='Deneme')
        SavedCollectionItem.objects.create(saved_item=item, collection=group)
        photo = BytesIO()
        Image.new('RGB', (2, 2), 'green').save(photo, format='PNG')
        reader.userprofile.photo.save('example.png', ContentFile(photo.getvalue()))
    finally:
        connections.close_all()
    return database, media


def rehearse(base):
    source, media = seed(base)
    snapshot = base / 'snapshot.sqlite3'
    with closing(sqlite3.connect(source)) as db, closing(sqlite3.connect(snapshot)) as backup:
        db.backup(backup)
        expected = list(db.iterdump())

    archive = base / 'backup.zip'
    with ZipFile(archive, 'w') as out:
        out.writestr('database.sqlite3.gz', gzip.compress(snapshot.read_bytes()))
        out.write(media / 'profile_photos/example.png', 'profile_photos/example.png')

    target = base / 'restore'
    target.mkdir()
    restored = target / 'database.sqlite3'
    with ZipFile(archive) as bundle:
        restored.write_bytes(gzip.decompress(bundle.read('database.sqlite3.gz')))
        bundle.extract('profile_photos/example.png', target)
    with closing(sqlite3.connect(restored)) as db:
        if db.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
            raise RuntimeError('SQLite bütünlük kontrolü başarısız.')
        if db.execute('PRAGMA foreign_key_check').fetchall() or list(db.iterdump()) != expected:
            raise RuntimeError('Şema veya kayıtlar eşleşmedi.')
        path, = db.execute("SELECT photo FROM core_userprofile WHERE photo <> ''").fetchone()
        if path != 'profile_photos/example.png' or (target / path).read_bytes() != (media / path).read_bytes():
            raise RuntimeError('Medya dosyası eşleşmedi.')
    print('Geçici SQLite geri yüklemesi başarılı. Şema, veriler, ilişkiler ve medya eşleşti.')


if __name__ == '__main__':
    with TemporaryDirectory(prefix='hafif-restore-') as directory:
        rehearse(Path(directory))
