"""Step 3a of 3 (strict data model): drop the free-text columns and put the
foreign keys in their place. 0032 then switches on enums, constraints,
generated TAT columns and the new indexes."""
import django.db.models.deletion
from django.db import migrations, models


def swap(model_name, field, to, related_name, null=False):
    return [
        migrations.RemoveField(model_name=model_name, name=field),
        migrations.RenameField(model_name=model_name, old_name=f'{field}_ref', new_name=field),
        migrations.AlterField(
            model_name=model_name, name=field,
            field=models.ForeignKey(null=null, blank=null, on_delete=django.db.models.deletion.PROTECT,
                                    related_name=related_name, to=to),
        ),
    ]


class Migration(migrations.Migration):

    dependencies = [
        ('claim_handling', '0030_map_reference_data'),
    ]

    operations = [
        *swap('claim', 'branch', 'claim_handling.branch', 'claims'),
        *swap('claim', 'underwriter', 'claim_handling.underwriter', 'claims'),
        *swap('claim', 'handler', 'claim_handling.handler', 'claims'),
        *swap('claim', 'circumstance', 'claim_handling.circumstance', 'claims'),
        *swap('motordetail', 'motor_class', 'claim_handling.motorclass', '+'),
        *swap('motordetail', 'assessor', 'claim_handling.assessor', '+', null=True),
        *swap('non_motordetail', 'cover_type', 'claim_handling.covertype', '+'),
        *swap('credit_lifedetail', 'claim_trigger', 'claim_handling.claimtrigger', '+'),
    ]
