import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("game", "0141_alter_rulebook_complexity"),
    ]

    operations = [
        migrations.AddField(
            model_name="rulebookflowchart",
            name="kind",
            field=models.CharField(
                choices=[("full", "Full Flow"), ("quick", "Quick Flow")],
                db_index=True, default="full", max_length=10,
            ),
        ),
        migrations.AddField(
            model_name="rulebookflowchart",
            name="quick_flow",
            field=models.ForeignKey(
                blank=True, null=True,
                help_text="（僅 Full Flow）此圖對應的 Quick Flow",
                limit_choices_to={"kind": "quick"},
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="full_flows", to="game.rulebookflowchart",
            ),
        ),
        migrations.RemoveConstraint(
            model_name="rulebookflowchart",
            name="uq_flowchart_rulebook_ruleset",
        ),
        migrations.AddConstraint(
            model_name="rulebookflowchart",
            constraint=models.UniqueConstraint(
                fields=("rulebook", "kind", "ruleset"),
                name="uq_flowchart_rulebook_kind_ruleset",
            ),
        ),
    ]
