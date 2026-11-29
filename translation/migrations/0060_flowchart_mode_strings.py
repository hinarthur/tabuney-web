"""流程圖分頁左側的三顆模式鈕：Full Flow / Step Flow / Quick Flow。"""

from django.db import migrations

STRINGS = {
    'game.flowchart.mode.full': {
        'en': 'Full Flow', 'zh': '完整流程', 'ja': 'フルフロー',
        'de': 'Voller Ablauf', 'fr': 'Flux complet', 'es': 'Flujo completo',
    },
    'game.flowchart.mode.step': {
        'en': 'Step Flow', 'zh': '逐步流程', 'ja': 'ステップフロー',
        'de': 'Schrittablauf', 'fr': 'Flux pas à pas', 'es': 'Flujo paso a paso',
    },
    'game.flowchart.mode.quick': {
        'en': 'Quick Flow', 'zh': '快速流程', 'ja': 'クイックフロー',
        'de': 'Kurzablauf', 'fr': 'Flux rapide', 'es': 'Flujo rápido',
    },
    'game.flowchart.mode.quick_unavailable': {
        'en': 'No Quick Flow for this ruleset',
        'zh': '此玩法沒有快速流程',
        'ja': 'このルールセットにはクイックフローがありません',
        'de': 'Für dieses Regelset gibt es keinen Kurzablauf',
        'fr': "Pas de flux rapide pour ce jeu de règles",
        'es': 'No hay flujo rápido para este conjunto de reglas',
    },
}


def add_strings(apps, schema_editor):
    Tribe = apps.get_model('translation', 'Tribe')
    Translation = apps.get_model('translation', 'Translation')
    for key, translations in STRINGS.items():
        for lang, value in translations.items():
            tribe = Tribe.objects.filter(language=lang).first()
            if tribe is None:
                continue
            Translation.objects.update_or_create(
                tribe=tribe, key=key,
                defaults={'value': value, 'is_synced': False},
            )


def remove_strings(apps, schema_editor):
    Translation = apps.get_model('translation', 'Translation')
    Translation.objects.filter(key__in=list(STRINGS.keys())).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('translation', '0059_survey_steps'),
    ]

    operations = [
        migrations.RunPython(add_strings, remove_strings),
    ]
