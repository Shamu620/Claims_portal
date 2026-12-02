"""Step 1 of 3 (strict data model): reference tables + temporary FK columns.

The free-text columns stay untouched here. 0030 maps their values onto the new
reference rows; 0031 swaps the columns.
"""
import django.db.models.deletion
import django.db.models.functions.text
from django.conf import settings
from django.db import migrations, models


def ref_model(name, extra_fields=(), constraint_fields=(), options=None):
    fields = [
        ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
        ('name', models.CharField(max_length=100)),
        ('is_active', models.BooleanField(default=True, help_text='Inactive values stay on old claims but cannot be '
                                                                  'chosen for new or edited ones.')),
        ('created_at', models.DateTimeField(auto_now_add=True)),
        *extra_fields,
    ]
    lower = name.lower()
    opts = {'ordering': ['name'], 'abstract': False}
    opts.update(options or {})
    opts['constraints'] = [models.UniqueConstraint(*[models.F(f) for f in constraint_fields],
                                                   django.db.models.functions.text.Lower('name'),
                                                   name=f'{lower}_name_ci_uniq')]
    return migrations.CreateModel(name=name, fields=fields, options=opts)


def temp_fk(model_name, name, to, null=True):
    return migrations.AddField(
        model_name=model_name, name=name,
        field=models.ForeignKey(null=null, blank=True, on_delete=django.db.models.deletion.PROTECT,
                                related_name='+', to=to),
    )


class Migration(migrations.Migration):

    dependencies = [
        ('claim_handling', '0028_search_indexes_and_field_cleanup'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        ref_model('Branch', options={'verbose_name_plural': 'branches'}),
        ref_model('Underwriter'),
        ref_model('Handler', extra_fields=[
            ('user', models.OneToOneField(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                                          related_name='handler_profile', to=settings.AUTH_USER_MODEL,
                                          help_text='Portal user who works as this handler (for "My claims").')),
        ]),
        ref_model('MotorClass', options={'verbose_name_plural': 'motor classes'}),
        ref_model('CoverType'),
        ref_model('ClaimTrigger'),
        ref_model('Assessor'),
        ref_model('Circumstance', extra_fields=[
            ('category', models.CharField(choices=[('Motor', 'Motor'), ('Non_Motor', 'Non-Motor'),
                                                   ('Credit_Life', 'Credit Life')], max_length=15)),
        ], constraint_fields=['category'], options={'ordering': ['category', 'name']}),

        temp_fk('claim', 'branch_ref', 'claim_handling.branch'),
        temp_fk('claim', 'underwriter_ref', 'claim_handling.underwriter'),
        temp_fk('claim', 'handler_ref', 'claim_handling.handler'),
        temp_fk('claim', 'circumstance_ref', 'claim_handling.circumstance'),
        temp_fk('motordetail', 'motor_class_ref', 'claim_handling.motorclass'),
        temp_fk('motordetail', 'assessor_ref', 'claim_handling.assessor'),
        temp_fk('non_motordetail', 'cover_type_ref', 'claim_handling.covertype'),
        temp_fk('credit_lifedetail', 'claim_trigger_ref', 'claim_handling.claimtrigger'),
    ]
