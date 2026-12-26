from django.db import migrations


class Migration(migrations.Migration):
    dependencies = (("archive", "0001_initial"),)
    operations = (
        migrations.RunSQL(
            "CREATE INDEX event_photos_photo_event_idx ON event_photos(photo_id,event_id)",
            "DROP INDEX event_photos_photo_event_idx",
        ),
        migrations.RunSQL(
            "CREATE INDEX faces_employee_photo_idx ON faces(employee_id,photo_id)",
            "DROP INDEX faces_employee_photo_idx",
        ),
    )
