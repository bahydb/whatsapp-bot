"""Texts of the mention lists and the help menu."""

from app.bot_texts.definitions import BotMessage
from app.bot_texts.texts.help_menu import DEFAULT_HELP_AR, DEFAULT_HELP_EN

GROUPS_AND_HELP_TEXTS = [
    BotMessage(
        key="err_mention_list_duplicate",
        name="قائمة المنشن: اسم محجوز",
        name_en="Mention List: Reserved Name",
        description="رسالة الخطأ عند محاولة إنشاء قائمة باسم أمر موجود",
        description_en="Error when a list would get the name of a command",
        default_text=(
            "❌ لا يمكن إنشاء قائمة منشن باسم `-{name_display}` لأن هذا الاسم محجوز لأمر آخر في البوت. يرجى اختيار اسم مختلف."
        ),
        placeholders=("{name_display}",),
    ),
    BotMessage(
        key="err_mention_list_format",
        name="قائمة المنشن: صيغة الإنشاء ناقصة",
        name_en="Mention List: Incomplete Create Format",
        description="رسالة المساعدة لصيغة إنشاء قائمة المنشن",
        description_en="Usage help shown when -add command format is incomplete",
        default_text=(
            "⚠️ صيغة الأمر غير مكتملة.\n"
            "الاستخدام الصحيح:\n"
            "`-add @عضو1 @عضو2 <اسم القائمة>`"
        ),
    ),
    BotMessage(
        key="err_mention_list_remove_format",
        name="قائمة المنشن: صيغة الإزالة ناقصة",
        name_en="Mention List: Incomplete Remove Format",
        description="رسالة المساعدة لصيغة إزالة أعضاء من قائمة المنشن",
        description_en="Usage help shown when -remove command format is incomplete",
        default_text=(
            "⚠️ صيغة الأمر غير مكتملة.\n"
            "الاستخدام الصحيح:\n"
            "`-remove @عضو <اسم القائمة>`"
        ),
    ),
    BotMessage(
        key="err_mention_list_delete_format",
        name="قائمة المنشن: صيغة الحذف ناقصة",
        name_en="Mention List: Incomplete Delete Format",
        description="رسالة المساعدة لصيغة حذف قائمة المنشن",
        description_en="Usage help shown when -delete command format is incomplete",
        default_text=(
            "⚠️ يرجى تحديد اسم القائمة المطلوب حذفها.\n"
            "`-delete <اسم القائمة>`"
        ),
    ),
    BotMessage(
        key="err_mention_list_not_found",
        name="قائمة المنشن: القائمة غير موجودة",
        name_en="Mention List: No Such List",
        description="رسالة الخطأ عند تعديل أو حذف قائمة غير موجودة",
        description_en="Error when changing or deleting a list that does not exist",
        default_text="⚠️ لا توجد قائمة منشن باسم `-{name_display}` في هذه المجموعة.",
        placeholders=("{name_display}",),
    ),
    BotMessage(
        key="err_mention_list_member_not_found",
        name="قائمة المنشن: العضو ليس في القائمة",
        name_en="Mention List: Member Not in List",
        description="رسالة الخطأ عند إزالة عضو غير موجود في القائمة",
        description_en="Error when removing somebody who is not in the list",
        default_text="⚠️ العضو المحدد غير موجود في قائمة المنشن `-{name_display}`.",
        placeholders=("{name_display}",),
    ),
    BotMessage(
        key="sys_mention_list_created",
        name="تأكيد إنشاء قائمة منشن (-add)",
        name_en="Mention List Created Confirmation (-add)",
        description="إشعار نجاح إنشاء قائمة منشن جديدة في المجموعة",
        description_en="Confirmation reply sent after creating a custom mention list",
        default_text=(
            "✅ تم إنشاء قائمة المنشن `-{name_display}` وحفظ {count} عضو فيها.\n"
            "يمكن لأي عضو في المجموعة استخدامها بكتابة: `-{name_display}`"
        ),
        placeholders=("{name_display}", "{count}"),
    ),
    BotMessage(
        key="sys_mention_list_updated",
        name="تأكيد إضافة أعضاء إلى قائمة منشن (-add)",
        name_en="Mention List Members Added (-add)",
        description="إشعار نجاح إضافة أعضاء إلى قائمة موجودة",
        description_en="Confirmation reply sent after adding members to an existing list",
        default_text=(
            "✅ تم تحديث قائمة المنشن `-{name_display}` (تمت إضافة {added} عضو جديد — الإجمالي: {count} عضو)."
        ),
        placeholders=("{name_display}", "{added}", "{count}"),
    ),
    BotMessage(
        key="sys_mention_list_deleted",
        name="تأكيد حذف قائمة منشن (-delete)",
        name_en="Mention List Deleted Confirmation (-delete)",
        description="إشعار نجاح حذف قائمة المنشن",
        description_en="Confirmation reply sent after deleting a custom mention list",
        default_text="🗑️ تم حذف قائمة المنشن `-{name_display}` من هذه المجموعة بنجاح.",
        placeholders=("{name_display}",),
    ),
    BotMessage(
        key="sys_mention_list_removed_members",
        name="تأكيد إزالة أعضاء من قائمة المنشن (-remove)",
        name_en="Mention List Members Removed (-remove)",
        description="إشعار نجاح إزالة أعضاء من قائمة المنشن وتحديث العدد",
        description_en="Confirmation reply sent after removing members from a mention list",
        default_text="✅ تمت إزالة {removed} عضو من قائمة المنشن `-{name_display}` (المتبقي: {count} عضو).",
        placeholders=("{name_display}", "{removed}", "{count}"),
    ),
    BotMessage(
        key="sys_mention_list_emptied",
        name="حذف قائمة منشن فارغة (-remove)",
        name_en="Empty Mention List Deleted (-remove)",
        description="إشعار حذف القائمة تلقائياً بعد إزالة آخر عضو فيها",
        description_en="Reply sent when a list disappears because its last member was removed",
        default_text=(
            "🗑️ تمت إزالة {removed} عضو من القائمة `-{name_display}`، وتم حذف القائمة تلقائياً لعدم بقاء أي أعضاء فيها."
        ),
        placeholders=("{name_display}", "{removed}"),
    ),
    BotMessage(
        key="sys_help_ar",
        name="قائمة الأوامر بالعربية (-المساعدة)",
        name_en="Bot Commands Help Menu (Arabic Text)",
        description="نص قائمة المساعدة والأوامر باللغة العربية",
        description_en="Arabic text of the bot commands and help instructions",
        default_text=DEFAULT_HELP_AR,
        legacy_setting_key="help_template_ar",
    ),
    BotMessage(
        key="sys_help_en",
        name="قائمة الأوامر بالإنجليزية (-help)",
        name_en="English Help Menu (-help)",
        description="نص قائمة المساعدة والأوامر باللغة الإنجليزية",
        description_en="English text of the bot commands and help instructions",
        default_text=DEFAULT_HELP_EN,
        legacy_setting_key="help_template_en",
    ),
    BotMessage(
        key="sys_ping",
        name="فحص الاتصال (-ping)",
        name_en="Ping Check (-ping)",
        description="الرد الذي يوضح أن البوت يعمل",
        description_en="Reply that shows the bot is running",
        default_text="🏓 البوت يعمل.",
        default_text_en="🏓 Pong! The bot is online.",
    ),
]
